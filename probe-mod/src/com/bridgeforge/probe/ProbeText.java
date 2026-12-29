package com.bridgeforge.probe;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

/** The text work of the log lines and the reload comparison. Uses no game class, so it can be tested without a core (106.3 area 8). */
final class ProbeText {

    static final int DIFF_LINE_CAP = 300;
    static final int MAX_SYSTEM_LINES = 50;

    private ProbeText() {
    }

    /**
     * One log line's worth of text: no field separator and no line break. Until 0.3.20 a '\r' stayed in the detail and any break in
     * the subject, and either cut the line in two for every reader. Python's splitlines also breaks at the other characters here.
     */
    static String clean(String text) {
        if (text == null) {
            return "";
        }
        StringBuilder out = new StringBuilder(text.length());
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            boolean lineBreak = (c >= 0x0a && c <= 0x0d) || (c >= 0x1c && c <= 0x1e) || c == 0x85 || c == 0x2028 || c == 0x2029;
            if (c == '\r' && i + 1 < text.length() && text.charAt(i + 1) == '\n') {
                continue; // a Windows break is one space
            }
            out.append(c == '|' ? '/' : lineBreak ? ' ' : c);
        }
        return out.toString();
    }

    /** The first line each side has alone, and how many such lines there are. */
    static String differences(String beforeText, String afterText) {
        List<String> before = Arrays.asList(beforeText.split("\n"));
        List<String> after = Arrays.asList(afterText.split("\n"));
        List<String> lost = minus(before, after);
        List<String> added = minus(after, before);
        return "only_before=" + first(lost) + ";only_after=" + first(added) + ";lines_only_before=" + lost.size()
                + ";lines_only_after=" + added.size();
    }

    /**
     * One text per star system whose line differs: its two lines, and the custom entities that are on one side only. Until 0.3.20
     * only the first differing system was named, so a second one was never seen. Past {@link #MAX_SYSTEM_LINES} the rest are listed
     * by id in a last text. {@code truncated}: the stored text was cut, so its last line is not whole and the systems after it are unknown.
     */
    static List<String> systemDifferences(String beforeText, String afterText, boolean truncated) {
        Map<String, String> before = byId(beforeText);
        Map<String, String> after = byId(afterText);
        if (truncated && !before.isEmpty()) {
            String last = new ArrayList<String>(before.keySet()).get(before.size() - 1);
            before.remove(last);
            for (String id : new ArrayList<String>(after.keySet())) {
                if (!before.containsKey(id)) {
                    after.remove(id);
                }
            }
        }
        Set<String> ids = new TreeSet<String>(before.keySet());
        ids.addAll(after.keySet());
        List<String> out = new ArrayList<String>();
        List<String> rest = new ArrayList<String>();
        for (String id : ids) {
            String was = before.get(id);
            String is = after.get(id);
            if (was != null && was.equals(is)) {
                continue;
            }
            if (out.size() >= MAX_SYSTEM_LINES) {
                rest.add(id);
                continue;
            }
            out.add("system=" + id + ";only_before=" + cap(was) + ";only_after=" + cap(is) + ";custom_lost=" + cap(join(minus(custom(was), custom(is))))
                    + ";custom_added=" + cap(join(minus(custom(is), custom(was)))));
        }
        if (!rest.isEmpty()) {
            out.add("more_systems=" + rest.size() + ";ids=" + join(rest));
        }
        if (truncated) {
            out.add("note=the stored text was cut, systems after its end were not compared one by one");
        }
        return out;
    }

    private static Map<String, String> byId(String text) {
        Map<String, String> lines = new LinkedHashMap<String, String>();
        for (String line : text.split("\n")) {
            if (line.length() > 0) {
                int end = line.indexOf(';');
                lines.put(end < 0 ? line : line.substring(0, end), line);
            }
        }
        return lines;
    }

    private static List<String> custom(String line) {
        int at = line == null ? -1 : line.indexOf(";custom=");
        String ids = at < 0 ? "" : line.substring(at + ";custom=".length());
        return ids.length() == 0 ? new ArrayList<String>() : Arrays.asList(ids.split(","));
    }

    /** What {@code from} has and {@code other} has not, counting repeats: two entities may share an id, and one of them may be lost. */
    private static List<String> minus(List<String> from, List<String> other) {
        Map<String, Integer> have = new LinkedHashMap<String, Integer>();
        for (String text : other) {
            Integer seen = have.get(text);
            have.put(text, seen == null ? 1 : seen + 1);
        }
        List<String> out = new ArrayList<String>();
        for (String text : from) {
            Integer seen = have.get(text);
            if (seen == null || seen == 0) {
                out.add(text);
            } else {
                have.put(text, seen - 1);
            }
        }
        return out;
    }

    private static String first(List<String> lines) {
        for (String line : lines) {
            if (line.length() > 0) {
                return cap(line);
            }
        }
        return "none";
    }

    private static String cap(String text) {
        if (text == null || text.length() == 0) {
            return "none";
        }
        return (text.length() > DIFF_LINE_CAP ? text.substring(0, DIFF_LINE_CAP) + "... (cut)" : text).replace(';', ',');
    }

    /**
     * What a reload took from the kinds that are only counted. The game makes the asteroids and junk anew (RC8-109), so a small change says
     * nothing and a fall of more than a tenth is worth a look; for a kind the probe does not know, every fall is. Fleets have their own
     * section, and what has expired is meant to go.
     */
    static List<String> fallenCounts(Map<String, Integer> before, Map<String, Integer> after) {
        List<String> out = new ArrayList<String>();
        for (Map.Entry<String, Integer> entry : before.entrySet()) {
            String kind = entry.getKey();
            if ("fleets".equals(kind) || "expired".equals(kind)) {
                continue;
            }
            int was = entry.getValue();
            int is = after.containsKey(kind) ? after.get(kind) : 0;
            boolean remade = "asteroids".equals(kind) || "junk".equals(kind);
            if (remade ? is * 10 < was * 9 : is < was) {
                out.add("kind=" + kind + ";before=" + was + ";after=" + is);
            }
        }
        return out;
    }

    static String join(Iterable<String> parts) {
        StringBuilder out = new StringBuilder();
        for (String part : parts) {
            out.append(out.length() > 0 ? "," : "").append(part);
        }
        return out.toString();
    }
}
