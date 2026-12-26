package net.karu.phone;

import android.app.Activity;
import android.content.Intent;

/**
 * "Call Karu" (the power button held, or a shortcut): starts a call that floats over the app on the screen (FloatCall)
 * and leaves at once; if one is on already, hangs up. Locked, or without voice control: the call on Karu's own screen.
 * Never seen: it only exists so the call starts from a visible screen, which Android wants for the microphone.
 */
public class CallActivity extends Activity {
    private boolean done;

    @Override
    protected void onResume() {
        super.onResume();
        if (done) return;
        done = true;
        if (!Karu.configured(this)) startActivity(new Intent(this, TalkActivity.class));
        else if (FloatCall.active()) FloatCall.end(this);
        else if (FloatCall.possible(this)) FloatCall.start(this);
        else startActivity(new Intent(this, TalkActivity.class).setAction(TalkActivity.ACTION_CALL));
        finish();
        overridePendingTransition(0, 0);
    }
}
