package com.bridgeforge.probe;

import com.fs.starfarer.api.Global;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * Opt-in save-and-reload fingerprint stage ({@code save_reload: {after_days, slot_note}} in bf_probe_config).
 *
 * Before: at in-game day N a transient EveryFrameScript logs {@code fingerprint|phase=before} lines, calls
 * CampaignUIAPI.cmdSave() (RC8-30, as Salvor's rig probe does) and, when the save returned true, stores the fingerprint in the
 * common file {@code bf_probe_fingerprint}. After: on the next game load whose campaign clock equals the stored timestamp the
 * fingerprint is recomputed, the stored one is logged again (source=file, so that log is self-contained), then
 * {@code phase=after} lines and {@code fingerprint|compare|equal=...;diff=<sections>} are logged.
 */
public final class SaveReloadStage {

    public static final String FILE = "bf_probe_fingerprint";
    private static final int STORED_TEXT_CAP = 40000;
    // The systems text names every custom entity (0.3.20), and a cut text cannot name what a later system lost.
    private static final int SYSTEMS_TEXT_CAP = 300000;
    // Under the game's 1 MB limit for a common file, which is a Fatal when passed (EXI08-VANILLA, 2026-09-28).
    private static final int FILE_CAP = 900000;
    private static final int SHORT_TEXT_CAP = 5000;
    // What the sections hold. 2 (0.3.20): systems by kind of entity. A stored text of another format would differ on every line.
    private static final int FORMAT = 2;

    private SaveReloadStage() {
    }

    /** Called from BfProbeModPlugin.onGameLoad after the rig gate. Never throws. */
    public static void onGameLoad() {
        try {
            ProbeConfig config = ProbeConfig.load();
            if (config.saveReloadAfterDays <= 0) {
                return;
            }
            long now = Global.getSector().getClock().getTimestamp();
            JSONObject stored = readStored();
            boolean sameFormat = stored != null && stored.optInt("v", 1) == FORMAT;
            if (sameFormat && stored.optLong("ts", -1L) == now) {
                compareAfterReload(config, stored);
                return;
            }
            if (stored != null && !sameFormat) {
                ProbeLog.emit("fingerprint", ProbeLog.STATUS_INFO, "skip", "stored fingerprint has format " + stored.optInt("v", 1)
                        + " (probe " + stored.optString("probe") + "), this probe compares format " + FORMAT + ": not compared");
            } else if (stored != null) {
                ProbeLog.emit("fingerprint", ProbeLog.STATUS_INFO, "skip",
                        "stored fingerprint is for ts=" + stored.optLong("ts", -1L) + ", this load is ts=" + now);
            }
            Global.getSector().addTransientScript(beforeScript(config, now));
        } catch (Throwable t) {
            ProbeLog.emit("fingerprint", ProbeLog.STATUS_FAIL, "stage", "load hook failed: " + t);
        }
    }

    private static JSONObject readStored() {
        try {
            if (!Global.getSettings().fileExistsInCommon(FILE)) {
                return null;
            }
            return new JSONObject(Global.getSettings().readTextFileFromCommon(FILE));
        } catch (Throwable t) {
            ProbeLog.emit("fingerprint", ProbeLog.STATUS_WARN, "skip", "stored fingerprint unreadable: " + t);
            return null;
        }
    }

    private static Map<String, String> computeAndLog(String phase, ProbeConfig config, Map<String, Integer> notCompared) {
        Map<String, String> sections = FingerprintSections.compute(config, notCompared);
        logComputed(phase, sections);
        ProbeLog.emit("fingerprint", ProbeLog.STATUS_INFO, "not-compared", "phase=" + phase + ";" + notCompared.toString()
                .replaceAll("[{} ]", "").replace(',', ';') + ";hyperspace=not_covered");
        return sections;
    }

    private static void logComputed(String phase, Map<String, String> sections) {
        for (String name : FingerprintSections.ORDER) {
            String text = sections.get(name);
            ProbeLog.emit("fingerprint", ProbeLog.STATUS_INFO, "phase=" + phase, "section=" + name
                    + ";count=" + FingerprintSections.lineCount(text) + ";len=" + text.length() + ";fnv=" + FingerprintSections.fnv64(text));
        }
    }

    private static JSONObject digestOf(String text, int cap) throws Exception {
        JSONObject digest = new JSONObject();
        digest.put("count", FingerprintSections.lineCount(text));
        digest.put("len", text.length());
        digest.put("fnv", FingerprintSections.fnv64(text));
        digest.put("truncated", text.length() > cap);
        digest.put("text", text.length() > cap ? text.substring(0, cap) : text);
        return digest;
    }

    private static void compareAfterReload(ProbeConfig config, JSONObject stored) throws Exception {
        JSONObject sections = stored.getJSONObject("sections");
        Map<String, JSONObject> before = new LinkedHashMap<String, JSONObject>();
        for (String name : FingerprintSections.ORDER) {
            JSONObject digest = sections.optJSONObject(name);
            if (digest != null) {
                before.put(name, digest);
                ProbeLog.emit("fingerprint", ProbeLog.STATUS_INFO, "phase=before", "section=" + name + ";count=" + digest.optInt("count")
                        + ";len=" + digest.optInt("len") + ";fnv=" + digest.optString("fnv") + ";source=file");
            }
        }
        Map<String, Integer> countedAfter = new TreeMap<String, Integer>();
        Map<String, String> after = computeAndLog("after", config, countedAfter);
        for (String fallen : ProbeText.fallenCounts(countsOf(stored.optJSONObject("not_compared")), countedAfter)) {
            ProbeLog.emit("fingerprint", ProbeLog.STATUS_WARN, "not-compared", fallen);
        }
        List<String> differing = new ArrayList<String>();
        for (String name : FingerprintSections.ORDER) {
            JSONObject digest = before.get(name);
            if (digest == null || !digest.optString("fnv").equals(FingerprintSections.fnv64(after.get(name)))) {
                differing.add(name);
                logDifference(name, digest == null ? "" : digest.optString("text"), after.get(name), digest != null && digest.optBoolean("truncated"));
            }
        }
        boolean equal = differing.isEmpty();
        StringBuilder diff = new StringBuilder();
        for (int i = 0; i < differing.size(); i++) {
            diff.append(i > 0 ? "," : "").append(differing.get(i));
        }
        ProbeLog.emit("fingerprint", equal ? ProbeLog.STATUS_INFO : ProbeLog.STATUS_FAIL, "compare",
                "equal=" + equal + ";diff=" + diff + ";sections=" + FingerprintSections.ORDER.length
                        + ";slot_note=" + stored.optString("slot_note"));
    }

    private static Map<String, Integer> countsOf(JSONObject stored) {
        Map<String, Integer> counts = new TreeMap<String, Integer>();
        Iterator<?> kinds = stored == null ? new ArrayList<String>().iterator() : stored.keys();
        while (kinds.hasNext()) {
            String kind = (String) kinds.next();
            counts.put(kind, stored.optInt(kind));
        }
        return counts;
    }

    private static void logDifference(String section, String before, String after, boolean truncated) {
        if (!"systems".equals(section)) {
            ProbeLog.emit("fingerprint", ProbeLog.STATUS_WARN, "diff", "section=" + section + ";" + ProbeText.differences(before, after)
                    + (truncated ? ";note=the stored text was cut" : ""));
            return;
        }
        for (String difference : ProbeText.systemDifferences(before, after, truncated)) {
            ProbeLog.emit("fingerprint", ProbeLog.STATUS_WARN, "diff", "section=systems;" + difference);
        }
    }

    /** Counts in-game days from the load (shared {@link DayCountScript}), then fingerprints, saves and stores. Runs once. */
    private static DayCountScript beforeScript(final ProbeConfig config, long start) {
        return new DayCountScript(start, config.saveReloadAfterDays, "fingerprint", new DayCountScript.Action() {
            @Override
            public void run() throws Exception {
                fingerprintAndSave(config);
            }
        });
    }

    private static void fingerprintAndSave(ProbeConfig config) throws Exception {
        long ts = Global.getSector().getClock().getTimestamp();
        Map<String, Integer> notCompared = new TreeMap<String, Integer>();
        Map<String, String> sections = computeAndLog("before", config, notCompared);
        boolean saved = Global.getSector().getCampaignUI().cmdSave(); // RC8-30
        ProbeLog.emit("fingerprint", saved ? ProbeLog.STATUS_INFO : ProbeLog.STATUS_FAIL, "save",
                "cmdSave returned " + saved + ";ts=" + ts + ";slot_note=" + config.saveReloadSlotNote);
        if (!saved) {
            return;
        }
        String text = storedText(config, ts, sections, notCompared, STORED_TEXT_CAP, SYSTEMS_TEXT_CAP);
        if (text.length() > FILE_CAP) {
            text = storedText(config, ts, sections, notCompared, SHORT_TEXT_CAP, SHORT_TEXT_CAP); // the digests still compare everything
        }
        Global.getSettings().writeTextFileToCommon(FILE, text);
        ProbeLog.emit("fingerprint", ProbeLog.STATUS_INFO, "stored", "file=" + FILE + ";ts=" + ts);
    }

    private static String storedText(ProbeConfig config, long ts, Map<String, String> sections, Map<String, Integer> notCompared,
                                     int cap, int systemsCap) throws Exception {
        JSONObject root = new JSONObject();
        root.put("v", FORMAT);
        root.put("ts", ts);
        root.put("slot_note", config.saveReloadSlotNote);
        root.put("probe", ProbeLog.VERSION);
        JSONObject stored = new JSONObject();
        for (Map.Entry<String, String> entry : sections.entrySet()) {
            stored.put(entry.getKey(), digestOf(entry.getValue(), "systems".equals(entry.getKey()) ? systemsCap : cap));
        }
        root.put("sections", stored);
        JSONObject counts = new JSONObject();
        for (Map.Entry<String, Integer> entry : notCompared.entrySet()) {
            counts.put(entry.getKey(), entry.getValue().intValue());
        }
        root.put("not_compared", counts);
        return root.toString();
    }
}
