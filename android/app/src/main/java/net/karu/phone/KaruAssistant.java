package net.karu.phone;

import android.service.voice.VoiceInteractionService;

/**
 * What makes Karu eligible as the "Digital assistant app" (Settings → Apps → Default apps), so holding the power
 * button opens it. The work happens in KaruSessionService; Android also insists on a recognizer (KaruRecognizer).
 */
public class KaruAssistant extends VoiceInteractionService {}
