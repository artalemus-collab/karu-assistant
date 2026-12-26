package net.karu.phone;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import android.webkit.MimeTypeMap;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Hands drive files (downloaded to the cache, see FilesPage) to other apps for "Open" and "Share". What androidx's
 * FileProvider does, without the library: content://net.karu.phone.drive/{dir}/{name}, read only, and only for the
 * app an intent grants it to (not exported).
 */
public class DriveFiles extends ContentProvider {
    static final String AUTHORITY = "net.karu.phone.drive";

    static File dir(Context c) { return new File(c.getCacheDir(), "drive"); }

    /** f is dir(c)/{sub}/{name}. */
    static Uri uri(File f) {
        return new Uri.Builder().scheme("content").authority(AUTHORITY)
                .appendPath(f.getParentFile().getName()).appendPath(f.getName()).build();
    }

    static String mime(String name) {
        int dot = name == null ? -1 : name.lastIndexOf('.');
        String t = dot < 0 ? null : MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substring(dot + 1).toLowerCase(Locale.ROOT));
        return t != null ? t : "application/octet-stream";
    }

    private File file(Uri u) throws FileNotFoundException {
        List<String> seg = u.getPathSegments();
        if (seg.size() != 2) throw new FileNotFoundException(u.toString());
        File base = dir(getContext()), f = new File(new File(base, seg.get(0)), seg.get(1));
        try {
            if (!f.getCanonicalPath().startsWith(base.getCanonicalPath() + File.separator) || !f.isFile())
                throw new FileNotFoundException(u.toString());
        } catch (IOException e) {
            throw new FileNotFoundException(u.toString());
        }
        return f;
    }

    @Override
    public boolean onCreate() { return true; }

    @Override
    public String getType(Uri u) { return mime(u.getLastPathSegment()); }

    @Override
    public Cursor query(Uri u, String[] cols, String sel, String[] args, String sort) {
        File f;
        try { f = file(u); } catch (FileNotFoundException e) { return null; }
        if (cols == null) cols = new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        List<String> names = new ArrayList<>();
        List<Object> values = new ArrayList<>();
        for (String c : cols) {
            if (OpenableColumns.DISPLAY_NAME.equals(c)) { names.add(c); values.add(f.getName()); }
            else if (OpenableColumns.SIZE.equals(c)) { names.add(c); values.add(f.length()); }
        }
        MatrixCursor m = new MatrixCursor(names.toArray(new String[0]), 1);
        m.addRow(values.toArray());
        return m;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri u, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) throw new SecurityException("read only");
        return ParcelFileDescriptor.open(file(u), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Uri insert(Uri u, ContentValues v) { throw new UnsupportedOperationException("read only"); }

    @Override
    public int delete(Uri u, String sel, String[] args) { return 0; }

    @Override
    public int update(Uri u, ContentValues v, String sel, String[] args) { return 0; }
}
