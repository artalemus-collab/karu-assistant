package net.karu.phone;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Base64;

import javax.net.ssl.SSLSocketFactory;

/**
 * Just enough of a WebSocket client (RFC 6455) for call mode (CallSession, the server's call.py): ws:// or wss://,
 * text and binary messages, ping/pong, close. Platform APIs only, like the rest of the app. Not for big frames or
 * extensions: the server sends neither. send*() may be called from any thread; read() from one.
 */
final class WebSocket {
    interface Listener {
        void text(String s);
        void binary(byte[] b);
    }

    private final Socket socket;
    private final DataInputStream in;
    private final OutputStream out;
    private final SecureRandom rnd = new SecureRandom();
    private volatile boolean closed;

    /** base: the app's server address (http(s)://host[:port]); path: "/call". */
    WebSocket(String base, String path, int connectTimeoutMs) throws IOException {
        URI u = URI.create(base);
        boolean tls = "https".equalsIgnoreCase(u.getScheme()) || "wss".equalsIgnoreCase(u.getScheme());
        int port = u.getPort() > 0 ? u.getPort() : tls ? 443 : 80;
        Socket s = tls ? SSLSocketFactory.getDefault().createSocket() : new Socket();
        s.connect(new InetSocketAddress(u.getHost(), port), connectTimeoutMs);
        s.setTcpNoDelay(true);
        if (tls) ((javax.net.ssl.SSLSocket) s).startHandshake();
        socket = s;
        out = s.getOutputStream();
        in = new DataInputStream(new BufferedInputStream(s.getInputStream()));
        byte[] key = new byte[16];
        rnd.nextBytes(key);
        String k = Base64.getEncoder().encodeToString(key);
        String host = u.getHost() + (u.getPort() > 0 ? ":" + u.getPort() : "");
        String req = "GET " + path + " HTTP/1.1\r\nHost: " + host + "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                + "Sec-WebSocket-Key: " + k + "\r\nSec-WebSocket-Version: 13\r\n\r\n";
        out.write(req.getBytes(StandardCharsets.US_ASCII));
        out.flush();
        String status = line(in);
        if (!status.contains(" 101")) { s.close(); throw new IOException("The server didn't take the call (" + status.trim() + ")"); }
        while (!line(in).isEmpty()) { /* headers: nothing needed from them */ }
    }

    private static String line(InputStream in) throws IOException {
        StringBuilder b = new StringBuilder();
        for (int c; (c = in.read()) != -1; ) {
            if (c == '\n') break;
            if (c != '\r') b.append((char) c);
        }
        return b.toString();
    }

    void sendText(String s) throws IOException { frame(0x1, s.getBytes(StandardCharsets.UTF_8), 0, -1); }

    void sendBinary(byte[] b, int off, int len) throws IOException { frame(0x2, b, off, len); }

    private synchronized void frame(int op, byte[] data, int off, int len) throws IOException {
        if (closed) throw new IOException("closed");
        if (len < 0) len = data.length - off;
        byte[] mask = new byte[4];
        rnd.nextBytes(mask);
        int head = 2 + (len < 126 ? 0 : len < 65536 ? 2 : 8) + 4;
        byte[] f = new byte[head + len];
        f[0] = (byte) (0x80 | op);
        int p = 2;
        if (len < 126) f[1] = (byte) (0x80 | len);
        else if (len < 65536) { f[1] = (byte) (0x80 | 126); f[2] = (byte) (len >> 8); f[3] = (byte) len; p = 4; }
        else { f[1] = (byte) (0x80 | 127); for (int i = 0; i < 8; i++) f[2 + i] = (byte) ((long) len >> (56 - 8 * i)); p = 10; }
        System.arraycopy(mask, 0, f, p, 4);
        p += 4;
        for (int i = 0; i < len; i++) f[p + i] = (byte) (data[off + i] ^ mask[i & 3]);
        out.write(f);
        out.flush();
    }

    /** Reads messages until the line closes (returns) or breaks (throws). */
    void read(Listener l) throws IOException {
        java.io.ByteArrayOutputStream msg = new java.io.ByteArrayOutputStream();
        int msgOp = 0;
        while (!closed) {
            int b0 = in.readUnsignedByte(), b1 = in.readUnsignedByte();
            boolean fin = (b0 & 0x80) != 0;
            int op = b0 & 0x0F;
            long len = b1 & 0x7F;
            if (len == 126) len = in.readUnsignedShort();
            else if (len == 127) len = in.readLong();
            byte[] mask = null;
            if ((b1 & 0x80) != 0) { mask = new byte[4]; in.readFully(mask); }
            if (len > 16 * 1024 * 1024) throw new IOException("frame too big");
            byte[] data = new byte[(int) len];
            in.readFully(data);
            if (mask != null) for (int i = 0; i < data.length; i++) data[i] ^= mask[i & 3];
            if (op == 0x8) { close(); return; }
            if (op == 0x9) { frame(0xA, data, 0, data.length); continue; }   // ping: pong
            if (op == 0xA) continue;
            if (op != 0) msgOp = op;
            msg.write(data);
            if (!fin) continue;
            byte[] all = msg.toByteArray();
            msg.reset();
            if (msgOp == 0x1) l.text(new String(all, StandardCharsets.UTF_8));
            else if (msgOp == 0x2) l.binary(all);
        }
    }

    void close() {
        if (closed) return;
        try { frame(0x8, new byte[]{0x03, (byte) 0xE8}, 0, 2); } catch (IOException ignored) {}
        closed = true;
        try { socket.close(); } catch (IOException ignored) {}
    }
}
