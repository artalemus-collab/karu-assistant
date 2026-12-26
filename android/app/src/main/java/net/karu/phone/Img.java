package net.karu.phone;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.LruCache;
import android.widget.ImageView;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Pictures from Karu (photo thumbnails, album covers), with the token, kept in memory while the app runs. */
final class Img {
    private static final LruCache<String, Bitmap> CACHE = new LruCache<String, Bitmap>(32 * 1024 * 1024) {
        @Override protected int sizeOf(String k, Bitmap b) { return b.getAllocationByteCount(); }
    };
    private static final ExecutorService POOL = Executors.newFixedThreadPool(4);

    private Img() {}

    static Bitmap cached(String path) { return path == null ? null : CACHE.get(path); }

    /** Shows `path` (a Karu path like /phone/photos/img/...) in v when it arrives, unless v was reused meanwhile. */
    static void load(ImageView v, String path, int maxPx) {
        v.setTag(path);
        Bitmap hit = cached(path);
        if (hit != null) { v.setImageBitmap(hit); return; }
        v.setImageDrawable(null);
        if (path == null || path.isEmpty()) return;
        Context c = v.getContext().getApplicationContext();
        POOL.execute(() -> {
            Bitmap b = fetch(c, path, maxPx);
            if (b != null) v.post(() -> { if (path.equals(v.getTag())) v.setImageBitmap(b); });
        });
    }

    /** Blocking: for the music notification's cover. */
    static Bitmap fetch(Context c, String path, int maxPx) {
        Bitmap hit = cached(path);
        if (hit != null) return hit;
        try {
            byte[] d = Karu.request(c, "GET", path, null, null, 30000);
            BitmapFactory.Options o = new BitmapFactory.Options();
            o.inJustDecodeBounds = true;
            BitmapFactory.decodeByteArray(d, 0, d.length, o);
            int s = 1;
            while (Math.max(o.outWidth, o.outHeight) / (s * 2) >= maxPx) s *= 2;
            o = new BitmapFactory.Options();
            o.inSampleSize = s;
            Bitmap b = BitmapFactory.decodeByteArray(d, 0, d.length, o);
            if (b != null) CACHE.put(path, b);
            return b;
        } catch (Exception e) {
            return null;
        }
    }
}
