package net.karu.phone;

import java.text.Normalizer;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/** Is this "hey Karu"? taskd/wakeword.py's match(any_accent=True), on the phone: the words come from its own Whisper. Kept the same by test_wakeword.py. */
final class WakeWords {
    private static final Set<String> NOISE = new HashSet<>(Arrays.asList("thank you", "thank you so much", "thank you very much", "thanks",
            "thanks for watching", "thank you for watching", "you", "bye", "bye bye", "goodbye", "oh", "uh", "um", "hmm", "mm", "okay", "so", "the end"));
    private static final Set<String> FIRST = new HashSet<>(Arrays.asList("hey", "hi", "hello", "ok", "okay", "a",
            "hei", "hay", "he", "heh", "eh", "ey", "hej", "ay", "aye", "hee"));
    private static final Set<String> NAMES = new HashSet<>(Arrays.asList("karu", "karoo", "caru", "karou", "caroo", "carou", "karru", "karo", "kahroo", "kuru", "curu", "carew", "flick"));
    private static final Set<String> PLAIN = new HashSet<>(Arrays.asList("karu", "karoo", "karou", "heikaru", "hikaru", "heykaru", "hekaru", "akaru"));

    private WakeWords() {}

    static String norm(String s) {
        String t = Normalizer.normalize(s == null ? "" : s, Normalizer.Form.NFKD).replaceAll("\\p{M}", "").toLowerCase(Locale.ROOT);
        t = t.replace('’', '\'').replace('`', '\'').replaceAll("[^a-z0-9' ]+", " ").replace("'", "");
        return t.replaceAll("\\s+", " ").trim();
    }

    /** The words after the phrase ("" if none) when it starts with the phrase, else null. */
    static String rest(String text) {
        String trimmed = text == null ? "" : text.trim();
        if (trimmed.matches("[\\[(].*[\\])]")) return null;
        String n = norm(trimmed);
        if (n.isEmpty() || NOISE.contains(n)) return null;
        List<String> w = Arrays.asList(n.split(" "));
        if (PLAIN.contains(w.get(0))) return String.join(" ", w.subList(1, w.size()));
        for (int i = 0; i < 2 && i + 1 < w.size(); i++) {
            if (FIRST.contains(w.get(i)) && NAMES.contains(w.get(i + 1))) return String.join(" ", w.subList(i + 2, w.size()));
        }
        return null;
    }
}
