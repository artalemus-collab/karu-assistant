package net.karu.phone;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The phone's own understanding of plain commands, ported from taskd/phone.py so they happen at once and with no signal:
 * the phone's music, alarms, timers, opening apps. Deliberately narrow: whatever the server would treat differently is
 * left to it (null). No Android here, so test_commands.py can hold it to phone.answer() phrase by phrase.
 */
final class Commands {
    static final class Hit {
        String say = "", kind = "", cmd = "", app = "", pkg = "", label = "", name = "", number = "", body = "";
        int hour, minute, seconds, index;
        Hit say(String s) { say = s; return this; }
        Hit kind(String k) { kind = k; return this; }
    }

    private static final int I = Pattern.CASE_INSENSITIVE;
    private static final String[] WORDS = {"a couple of", "forty five", "seventeen", "thirteen", "fourteen", "eighteen", "nineteen", "fifteen", "sixteen", "seventy",
            "twenty", "eleven", "twelve", "thirty", "ninety", "three", "seven", "eight", "forty", "fifty", "sixty", "zero", "four", "five", "nine", "one", "two", "six", "ten", "an", "a"};
    private static final List<String> NUM_NAMES = Arrays.asList("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
            "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty");
    private static final String NUMW;
    static {
        StringBuilder b = new StringBuilder("\\d+(?:[.,]\\d+)?");
        for (String w : WORDS) if (!w.equals("seventy")) b.append('|').append(w);
        NUMW = b.toString();
    }

    private static final Pattern POLITE = Pattern.compile("^(?:(?:can|could|would|will) you(?: please)?|please|just|i want(?: you)? to|i'?d like(?: you)? to|let'?s|go ahead and)\\s+", I);
    private static final Pattern ON_PHONE = Pattern.compile("\\b(?:on|in|from|to) (?:my|the) phone\\b", I);
    // what the server looks at first, or differently: not for here
    private static final Pattern NOT_HERE = Pattern.compile("\\b(?:whats ?app|what'?s ?app|what'?s ?up|whatsup|server|photos?|pictures?|pics?|images?|files?|drive|documents?|calendar|agenda|diary|schedule|"
            + "listen\\w*|wake word|messages?|texts?|screen|notifications?)\\b"
            + "|^(?:play|put on|turn on|switch on|start|tune in|turn|switch|put|move)\\b.*\\bphone\\b|\\band\\b.*\\b(?:open|launch)\\b|^(?:open|launch|go to|go on) .+ and ", I);

    private static final Pattern ALARM = Pattern.compile("(?:^|\\b(?:set|put|make|create)(?: me)? (?:an |my |the |a )?)(?:alarm(?: clock)?)(?: for| at| to| on)?\\s+(?<when>[^?]*\\d[^?]*|[^?]*\\b(?:"
            + "eight|eleven|five|four|half|midnight|nine|noon|one|quarter|seven|six|ten|three|twelve|two)\\b[^?]*)$|^(?:please )?wake me(?: up)?(?: for| at| to| on)?\\s+(?<when2>.+)$", I);
    private static final Pattern WAKE_IN = Pattern.compile("^(?:please )?wake me(?: up)? in (?<dur>.+)$", I);
    private static final Pattern TIMER = Pattern.compile("(?:^|\\b(?:set|start|put)(?: me)? )(?:a |the )?timer (?:for |of |on )?(?<dur>[^?]+)$|^(?:please )?(?:set |start )?(?:a |an )?(?<dur2>.+?) timer$", I);
    private static final Pattern BARE_ALARM = Pattern.compile("^(?:please )?(?:set|make|put|create) (?:an |a |me an |the |my )?alarm(?: clock)?$", I);
    private static final Pattern SHOW_ALARMS = Pattern.compile("^(?:show|open|what are|list)(?: me)? (?:my |the )?(?:alarms|timers)$|^(?:cancel|delete|remove|turn off|stop) (?:my |the |all )?(?:alarms?|timers?)$", I);
    private static final Pattern FOLLOW_LEAD = Pattern.compile("^(?:(?:no|ok|okay|yes|sorry|um|uh|actually)[, ]+)*(?:(?:what|how) about|make it|change it to|set it (?:to|for|at)|i (?:said|meant|set|mean|want)|for|at|to)?\\s*", I);
    private static final Pattern TIME_WORDS = Pattern.compile("\\b(?:\\d{1,4}|[ap]m|in|the|morning|evening|afternoon|tonight|today|tomorrow|o'?clock|noon|midnight|half|quarter|past|to|instead|please|then|alarm|" + NUMW + ")\\b|[:.]", I);
    private static final Pattern AMPM_SAID = Pattern.compile("\\b(?:[ap]m|[ap]\\.m|morning|evening|afternoon|tonight|night)\\b|\\d[ap]m", I);
    private static final Pattern MEDIA = Pattern.compile("^(?<cmd>pause|stop|resume|play|continue|unpause|next|skip|previous|go back|back)(?: (?:the |this )?(?:music|song|track|it|this|one|podcast|audio))?(?: song| track)?(?<phone> (?:on|in) (?:my |the )?phone)?$", I);
    private static final String N = "(?:\\s+(?:the\\s+)?(?:music|song|track|one|playback|it))?";
    private static final Pattern M_PAUSE = Pattern.compile("(?:pause|stop)(?:\\s+the)?" + N + "|be quiet|silence|(?:just\\s+)?(?:turn|tur|switch|shut)\\s+off\\s+(?:the\\s+)?(?:current\\s+)?(?:music|song)|(?:turn|tur|switch|shut)\\s+(?:it|the music)\\s+off");
    private static final Pattern M_RESUME = Pattern.compile("(?:resume|continue|unpause|keep playing)(?:\\s+the)?" + N + "(?:\\s+playing)?");
    private static final Pattern M_NEXT = Pattern.compile("(?:the\\s+)?(?:next|skip)(?:\\s+(?:this|the))?" + N + "|play(?:\\s+the)?\\s+next(?:\\s+(?:song|track|one))?|(?:put|switch to|go to|change to|skip to)(?:\\s+on)?(?:\\s+the)?\\s+next(?:\\s+(?:song|track|one))?|(?:switch|change)\\s+(?:the\\s+)?(?:song|track)|(?:(?:put on|put|play)\\s+)?(?:another|a different)\\s+(?:song|track|one)");
    private static final Pattern M_PREV = Pattern.compile("(?:previous|prev|go back|back)(?:\\s+(?:a|the))?" + N + "|(?:play|go back to|back to)(?:\\s+the)?\\s+(?:previous|last)(?:\\s+(?:song|track|one))?|(?:the\\s+)?last song");
    private static final Pattern OPEN = Pattern.compile("^(?:open|launch|start|show(?: me)?|go to)\\s+(?:the |my )?(?<what>.+?)(?: app)?(?: on (?:my |the )?phone)?$", I);
    private static final List<String> SCREENS = Arrays.asList("calendar", "agenda", "music", "photos", "gallery", "pictures", "immich", "home", "home assistant", "lights", "server", "server status", "files", "drive", "karu drive", "documents", "karu");
    private static final Pattern CALL = Pattern.compile("^(?:karu,? )?(?:call|phone|ring|dial) (?!me\\b)(?<who>[\\w' -]+?)(?: on (?:the )?phone| now| please)?[.!?]*$", I);
    private static final Pattern SMS = Pattern.compile("^(?:karu,? )?(?:send )?(?:a )?(?:text|message|sms)(?: to)? (?<rest>.+)$", I);
    private static final Pattern SMS_SEP = Pattern.compile("^(?<who>[\\w' -]+?)(?:,| saying| that|:) (?<body>.+)$", I);
    private static final Pattern WA_CALL = Pattern.compile("^(?:call|ring) (?<who>[\\w' -]+?) (?:on|in|over|through|via|with|using) (?:whats ?app|what'?s ?app|what'?s ?up|whatsup)$|^(?:whats ?app|what'?s ?app|what'?s ?up|whatsup) call (?<who2>[\\w' -]+?)$", I);
    private static final Pattern POST_SLIP = Pattern.compile("\\b(?:post|pulse|paws|pose) (?=(?:the |this )?(?:music|song|track)\\b)", I);

    private Commands() {}

    /** The words of a command: no "hey Karu", no "can you please". phone._plain(). */
    static String plain(String text) {
        String t = rstrip(text.trim(), ".!? ");
        t = t.replaceFirst("(?i)^(?:(?:hey|hi|hei|ok|okay),?\\s+)?karu[,:!.]?\\s+", "");
        t = t.replaceFirst("(?i)^(?:hey|hi|hei|hay|he|ok|okay),?\\s+(?:caru|karo|caro|karoo|caroo|karou|carou|karru|kuru|curu)[,:!.]?\\s+", "");
        t = t.replaceFirst("(?i),?\\s+karu$", "");
        for (int i = 0; i < 2; i++) t = rstrip(POLITE.matcher(t).replaceFirst(""), ".!? ");
        return t;
    }

    private static String rstrip(String s, String chars) {
        int e = s.length();
        while (e > 0 && chars.indexOf(s.charAt(e - 1)) >= 0) e--;
        return s.substring(0, e);
    }

    static String norm(String s) { return (s == null ? "" : s.toLowerCase(Locale.ROOT)).replaceAll("[^a-z0-9 ]+", "").trim(); }

    /**
     * The command in these words, or null for the server. media: "playing:App", "paused:App" or "". offline: there's no
     * server to ask, so a paused phone's music is the only music. apps: normalized label -> {pkg, label}.
     */
    static Hit fast(String text, String media, int nowMinutes, boolean alarmRecent, boolean offline, Map<String, String[]> apps) {
        String t = plain(POST_SLIP.matcher(text).replaceAll("pause "));
        if (t.isEmpty() || NOT_HERE.matcher(t).find()) return null;
        Hit h = alarmRecent ? followup(t, nowMinutes) : null;
        if (h == null) h = alarm(t, nowMinutes);
        if (h == null) h = media(t, media, offline);
        if (h == null) h = open(t, apps);
        return h;
    }

    // ---------------- alarms and timers ----------------

    private static Integer num(String w) {
        if (w.matches("\\d+")) return Integer.valueOf(w);
        int i = NUM_NAMES.indexOf(w);
        if (i >= 0) return i;
        switch (w) {
            case "thirty": return 30;
            case "forty": return 40;
            case "forty five": return 45;
            case "fifty": return 50;
            case "sixty": return 60;
            case "ninety": return 90;
            case "a": case "an": return 1;
            case "a couple of": return 2;
            default: return null;
        }
    }

    /** phone.duration(): seconds, or -1. */
    static int duration(String s0) {
        String s = s0.toLowerCase(Locale.ROOT).replace("-", " ").trim();
        if (s.matches("(?:a |an )?half (?:an )?hour")) return 1800;
        if (s.matches("(?:a |an )?quarter (?:of an )?hour")) return 900;
        double total = 0;
        boolean found = false;
        Matcher m = Pattern.compile("(" + NUMW + ")\\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\\b").matcher(s);
        while (m.find()) {
            String n = m.group(1).replace(",", ".");
            double v = n.matches("\\d.*") ? Double.parseDouble(n) : num(n);
            char u = m.group(2).charAt(0);
            total += v * (u == 'h' ? 3600 : u == 'm' ? 60 : 1);
            found = true;
        }
        if (found && Pattern.compile("\\band a half\\b").matcher(s).find()) {
            Matcher u = Pattern.compile("(hours?|minutes?)\\s+and a half").matcher(s);
            if (u.find()) total += u.group(1).startsWith("h") ? 1800 : 30;
        }
        return found && total > 0 && total <= 24 * 3600 ? (int) total : -1;
    }

    /** phone.alarm_time(): {hour, minute}, or null. */
    static int[] alarmTime(String s0) {
        String s = s0.toLowerCase(Locale.ROOT).replaceAll("(\\d)\\.(\\d)", "$1:$2").replace(".", "").trim();
        s = s.replaceAll("(\\d)\\s*([ap])\\s?m\\b", "$1 $2m");
        if (find("\\b(noon|midday)\\b", s)) return new int[]{12, 0};
        if (find("\\bmidnight\\b", s)) return new int[]{0, 0};
        boolean pm = find("\\b(pm|p m|evening|afternoon|tonight)\\b", s), am = find("\\b(am|a m|morning)\\b", s);
        int h, mi;
        Matcher m = Pattern.compile("\\b(half|quarter) (past|to) (" + NUMW + ")\\b").matcher(s);
        Matcher d = Pattern.compile("(?<!\\d)(\\d{1,2})[: ]?(\\d{2})?(?!\\d)").matcher(s);
        Matcher w = Pattern.compile("\\b(" + NUMW + ")(?: (" + NUMW + "))?\\b").matcher(s);
        if (m.find()) {
            Integer n = num(m.group(3));
            if (n == null) return null;
            h = n;
            mi = m.group(1).equals("half") ? 30 : 15;
            if (m.group(2).equals("to")) { h = Math.floorMod(h - 1, 24); mi = 60 - mi; }
        } else if (d.find()) {
            h = Integer.parseInt(d.group(1));
            mi = d.group(2) == null ? 0 : Integer.parseInt(d.group(2));
        } else if (w.find()) {
            Integer a = num(w.group(1)), b = w.group(2) == null ? Integer.valueOf(0) : num(w.group(2));
            if (a == null || b == null) return null;
            h = a;
            mi = b;
        } else {
            return null;
        }
        if (h > 23 || mi > 59) return null;
        if (pm && h < 12) h += 12;
        if (am && h == 12) h = 0;
        return new int[]{h, mi};
    }

    private static boolean find(String rx, String s) { return Pattern.compile(rx).matcher(s).find(); }

    private static int[] upcoming(int[] hm, String said, int nowMinutes) {
        int h = hm[0], mi = hm[1];
        if (h < 1 || h > 12 || AMPM_SAID.matcher(said).find()) return hm;
        int a = h % 12, b = h % 12 + 12;
        int da = Math.floorMod(a * 60 + mi - nowMinutes, 1440), db = Math.floorMod(b * 60 + mi - nowMinutes, 1440);
        return new int[]{da <= db ? a : b, mi};
    }

    private static Hit alarmHit(int[] hm) {
        Hit x = new Hit().kind("alarm").say(String.format(Locale.ROOT, "Alarm set for %02d:%02d.", hm[0], hm[1]));
        x.hour = hm[0];
        x.minute = hm[1];
        x.label = "Karu";
        return x;
    }

    private static Hit followup(String t, int nowMinutes) {
        String when = FOLLOW_LEAD.matcher(t).replaceFirst("").replaceAll("(\\d)\\s*([apAP])\\.?\\s?[mM]\\b\\.?", "$1 $2m");
        if (when.isEmpty() || !TIME_WORDS.matcher(when).replaceAll("").replaceAll("[ ,]", "").isEmpty()) return null;
        int[] hm = alarmTime(when);
        return hm == null ? null : alarmHit(upcoming(hm, when, nowMinutes));
    }

    private static String sayDuration(int sec) {
        int h = sec / 3600, mi = sec % 3600 / 60, s = sec % 60;
        List<String> parts = new ArrayList<>();
        if (h > 0) parts.add(h + " hour" + (h != 1 ? "s" : ""));
        if (mi > 0) parts.add(mi + " minute" + (mi != 1 ? "s" : ""));
        if (s > 0) parts.add(s + " second" + (s != 1 ? "s" : ""));
        return String.join(" and ", parts);
    }

    private static Hit timerHit(int sec, String label) {
        Hit x = new Hit().kind("timer").say("Timer set for " + sayDuration(sec) + ".");
        x.seconds = sec;
        x.label = label;
        return x;
    }

    private static Hit alarm(String t, int nowMinutes) {
        Matcher m = WAKE_IN.matcher(t);
        if (m.find()) {
            int sec = duration(m.group("dur"));
            if (sec > 0) return timerHit(sec, "Wake up");
        }
        m = TIMER.matcher(t);
        if (m.find()) {
            int sec = duration(m.group("dur") != null ? m.group("dur") : m.group("dur2"));
            if (sec > 0) return timerHit(sec, "Karu timer");
        }
        m = ALARM.matcher(t);
        if (m.find()) {
            String raw = m.group("when") != null ? m.group("when") : m.group("when2");
            String when = raw.replaceAll("\\b(tomorrow|today)\\b", "");
            int[] hm = alarmTime(when);
            if (hm == null) return new Hit().kind("ask_alarm").say("What time should I set the alarm for?");
            return alarmHit(m.group("when2") != null ? hm : upcoming(hm, when, nowMinutes));
        }
        if (BARE_ALARM.matcher(t).find()) return new Hit().kind("ask_alarm").say("What time should I set the alarm for?");
        if (SHOW_ALARMS.matcher(t).find()) return new Hit().kind("show_alarms").say("Here are your alarms.");
        return null;
    }

    // ---------------- the phone's music ----------------

    private static Hit media(String t, String media, boolean offline) {
        String cmd, word;
        boolean asked;
        Matcher m = MEDIA.matcher(t);
        if (m.find()) {
            word = m.group("cmd").toLowerCase(Locale.ROOT);
            asked = m.group("phone") != null;
            switch (word) {
                case "stop": cmd = "pause"; break;
                case "continue": case "resume": case "unpause": cmd = "play"; break;
                case "skip": cmd = "next"; break;
                case "go back": case "back": cmd = "previous"; break;
                default: cmd = word;
            }
        } else {
            asked = ON_PHONE.matcher(t).find();
            String p = rstrip(ON_PHONE.matcher(t).replaceAll("").trim().toLowerCase(Locale.ROOT).replaceAll("\\s+", " "), " .!?,").replaceFirst(",?\\s+please$", "").trim();
            if (M_PAUSE.matcher(p).matches()) cmd = "pause";
            else if (M_RESUME.matcher(p).matches()) cmd = "play";
            else if (M_NEXT.matcher(p).matches()) cmd = "next";
            else if (M_PREV.matcher(p).matches()) cmd = "previous";
            else return null;
            word = cmd;
        }
        int colon = media == null ? -1 : media.indexOf(':');
        String state = colon < 0 ? "" : media.substring(0, colon), app = colon < 0 ? "" : media.substring(colon + 1);
        boolean paused = state.equals("paused");
        if (!(asked || state.equals("playing") || (paused && cmd.equals("play") && !word.equals("play")) || (paused && offline))) return null;
        // nothing said to be playing: still tried, as phone.media_action does (Actions.media sends the media key then)
        Hit x = new Hit().kind("media");
        x.cmd = cmd;
        x.app = app;
        x.say = cmd.equals("pause") ? "Paused." : cmd.equals("play") ? "Playing." : cmd.equals("next") ? "Next one." : "Going back.";
        return x;
    }

    // ---------------- apps ----------------

    private static Hit open(String t, Map<String, String[]> apps) {
        Matcher m = OPEN.matcher(t);
        if (!m.find()) return null;
        String what = norm(m.group("what"));
        if (what.isEmpty() || SCREENS.contains(what) || apps == null) return null;
        String[] hit = apps.get(what);
        if (hit == null) for (Map.Entry<String, String[]> e : apps.entrySet()) if (e.getKey().startsWith(what + " ")) { hit = e.getValue(); break; }
        if (hit == null) {
            String near = closest(what, apps.keySet(), 0.8);
            if (near != null) hit = apps.get(near);
        }
        if (hit == null) return null;
        Hit x = new Hit().kind("open").say("Opening " + hit[1] + ".");
        x.pkg = hit[0];
        x.label = hit[1];
        return x;
    }

    /** difflib's ratio: twice the matching characters over the total, by longest common blocks. */
    static double ratio(String a, String b) {
        if (a.isEmpty() && b.isEmpty()) return 1;
        return 2.0 * matching(a, 0, a.length(), b, 0, b.length()) / (a.length() + b.length());
    }

    private static int matching(String a, int a0, int a1, String b, int b0, int b1) {
        int best = 0, ba = a0, bb = b0;
        for (int i = a0; i < a1; i++) {
            for (int j = b0; j < b1; j++) {
                int k = 0;
                while (i + k < a1 && j + k < b1 && a.charAt(i + k) == b.charAt(j + k)) k++;
                if (k > best) { best = k; ba = i; bb = j; }
            }
        }
        if (best == 0) return 0;
        return best + matching(a, a0, ba, b, b0, bb) + matching(a, ba + best, a1, b, bb + best, b1);
    }

    static String closest(String want, Iterable<String> options, double cutoff) {
        String best = null;
        double top = cutoff;
        for (String o : options) {
            double r = ratio(want, o);
            if (r >= top && (best == null || r > top)) { best = o; top = r; }
        }
        return best;
    }

    // ---------------- with no server: calls and texts, from the phone's own contacts ----------------

    /** phone.find_contact(): the index of the best name for a spoken one, or -1. */
    static int findContact(List<String> names, String name, boolean close) {
        String want = norm(name);
        if (want.isEmpty()) return -1;
        for (int test = 0; test < 3; test++) {
            int hit = -1, count = 0;
            for (int i = 0; i < names.size(); i++) {
                String n = norm(names.get(i));
                if (test == 0 ? n.equals(want) : test == 1 ? n.split(" ")[0].equals(want) : n.startsWith(want + " ")) { if (count++ == 0) hit = i; }
            }
            if (count == 1) return hit;
        }
        if (!close) return -1;
        java.util.LinkedHashMap<String, Integer> forms = new java.util.LinkedHashMap<>();
        for (int i = 0; i < names.size(); i++) {
            String n = norm(names.get(i));
            forms.putIfAbsent(n, i);
            forms.putIfAbsent(n.split(" ")[0], i);
        }
        String near = closest(want, forms.keySet(), 0.75);
        return near == null ? -1 : forms.get(near);
    }

    /** What to do with these words when the server can't be reached: "call X", "text X ...". names: the contacts. */
    static Hit offline(String text, List<String> names) {
        String t = plain(text);
        Matcher m = WA_CALL.matcher(t);
        if (m.find()) {
            int i = findContact(names, m.group("who") != null ? m.group("who") : m.group("who2"), true);
            if (i < 0) return null;
            Hit x = new Hit().kind("wa_call").say("Calling " + names.get(i) + " on WhatsApp.");
            x.name = names.get(i);
            x.index = i;
            return x;
        }
        m = SMS.matcher(t);
        if (m.find()) {
            String rest = m.group("rest");
            Matcher sep = SMS_SEP.matcher(rest);
            boolean hasSep = sep.find();
            String[] w = rest.split("\\s+");
            List<String[]> tries = new ArrayList<>();
            if (hasSep) tries.add(new String[]{sep.group("who"), sep.group("body")});
            for (int n : new int[]{2, 1, 3}) {
                if (w.length > n) tries.add(new String[]{String.join(" ", Arrays.copyOfRange(w, 0, n)), String.join(" ", Arrays.copyOfRange(w, n, w.length))});
            }
            for (String[] tr : tries) {
                int i = findContact(names, tr[0], !tr[0].contains(" ") || hasSep);
                if (i < 0) continue;
                String body = tr[1].trim();
                if (body.isEmpty()) continue;
                body = body.substring(0, 1).toUpperCase(Locale.ROOT) + body.substring(1);
                Hit x = new Hit().kind("sms").say("Text " + names.get(i) + ": “" + body + "”. Send it?");
                x.name = names.get(i);
                x.body = body;
                x.index = i;
                return x;
            }
            return null;
        }
        m = CALL.matcher(t);
        if (m.find()) {
            int i = findContact(names, m.group("who"), true);
            if (i < 0) return null;
            Hit x = new Hit().kind("call").say("Calling " + names.get(i) + ".");
            x.name = names.get(i);
            x.index = i;
            return x;
        }
        return null;
    }
}
