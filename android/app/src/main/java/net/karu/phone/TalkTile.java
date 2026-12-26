package net.karu.phone;

import android.annotation.SuppressLint;
import android.app.PendingIntent;
import android.content.Intent;
import android.os.Build;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/** A "Talk to Karu" tile in Quick Settings: one swipe down, one tap, and Karu is listening. */
public class TalkTile extends TileService {
    @Override
    public void onStartListening() {
        Tile t = getQsTile();
        if (t == null) return;
        t.setState(Tile.STATE_INACTIVE);
        t.updateTile();
    }

    @Override
    @SuppressLint("StartActivityAndCollapseDeprecated")   // only below Android 14, where it's the only way
    @SuppressWarnings("deprecation")
    public void onClick() {
        Intent i = new Intent(this, TalkActivity.class).setAction(TalkActivity.ACTION_LISTEN)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        if (Build.VERSION.SDK_INT >= 34)
            startActivityAndCollapse(PendingIntent.getActivity(this, 0, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
        else startActivityAndCollapse(i);
    }
}
