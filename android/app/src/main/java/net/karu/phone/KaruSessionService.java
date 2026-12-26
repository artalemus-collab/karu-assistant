package net.karu.phone;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.service.voice.VoiceInteractionSession;
import android.service.voice.VoiceInteractionSessionService;

/** Power button held (or the assist gesture): a call with Karu over the screen (CallActivity), or, if that's
 *  switched off in Settings, the talk screen, already listening; then step aside. */
public class KaruSessionService extends VoiceInteractionSessionService {
    @Override
    public VoiceInteractionSession onNewSession(Bundle args) { return new Session(this); }

    static final class Session extends VoiceInteractionSession {
        Session(Context c) { super(c); }

        @Override
        public void onShow(Bundle args, int flags) {
            super.onShow(args, flags);
            Intent i = Karu.prefs(getContext()).getBoolean("power_call", true) ? new Intent(getContext(), CallActivity.class)
                    : new Intent(getContext(), TalkActivity.class).setAction(TalkActivity.ACTION_LISTEN);
            startAssistantActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            hide();
        }
    }
}
