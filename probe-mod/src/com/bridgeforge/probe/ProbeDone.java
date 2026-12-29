package com.bridgeforge.probe;

import com.fs.starfarer.api.Global;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Clean exit when done: once the configured run is complete (the campaign checks ran and the last round of the combat mission
 * ended) the probe writes the {@code bf_probe_done} common file with the manifest id and a summary, and logs
 * {@code BF-PROBE|<version>|done|manifest_id=<id>|stages=campaign,combat}. The harness watches for the file and closes the game
 * window gracefully instead of killing the process. Only the SettingsAPI common-file methods are used (javap RC8
 * starfarer.api.jar, 2026-10-20: readTextFileFromCommon, writeTextFileToCommon, fileExistsInCommon).
 */
final class ProbeDone {

    static final String FILE = "bf_probe_done";
    private static final int DEFAULT_CAP = 30; // as bfprobe_combat's MissionDefinition

    private static boolean campaignDone = false;
    private static boolean combatDone = false;
    private static boolean written = false;
    private static int rounds = 0; // as last read from the config; 0: never read

    private ProbeDone() {
    }

    static void campaignEnded() {
        ProbeExercised.emitAll();
        readRounds();
        campaignDone = true;
        writeIfComplete();
    }

    /**
     * Called once when a combat round ends: advances the round counter (0.3.3; the mission definition only reads it) and,
     * after the last of the configured slices, completes the run.
     */
    static void combatEnded() {
        ProbeExercised.emitAll();
        if (isLastRound(ProbeFiles.advanceCombatRound())) {
            combatDone = true;
        }
        writeIfComplete();
    }

    private static boolean isLastRound(int ended) {
        readRounds();
        // 0.3.20: this said "last" when the config could not be read, which closed the game before the later rounds. Now the
        // number read earlier in the run counts; without one the run is not called complete, and the harness ends it by its time limit.
        return rounds > 0 && ended % rounds == rounds - 1;
    }

    private static void readRounds() {
        try {
            ProbeConfig config = ProbeConfig.load();
            int cap = config.combatCapPerSide > 0 ? config.combatCapPerSide : DEFAULT_CAP;
            int total = config.variantByHull.size();
            rounds = total == 0 ? 1 : (total + 2 * cap - 1) / (2 * cap);
        } catch (Throwable t) {
            ProbeLog.emit("done", ProbeLog.STATUS_WARN, "rounds", "the config could not be read ("
                    + (rounds == 0 ? "the number of combat rounds is not known" : "using the " + rounds + " combat round(s) read before") + "): " + t);
        }
    }

    private static void writeIfComplete() {
        if (written || !campaignDone || !combatDone) {
            return;
        }
        written = true;
        try {
            String id = ProbeRun.manifestId();
            JSONObject marker = new JSONObject();
            marker.put("manifest_id", id);
            marker.put("version", ProbeLog.VERSION);
            marker.put("stages", new JSONArray().put("campaign").put("combat"));
            marker.put("summary", "campaign checks and the last combat round ended");
            marker.put("timestampMillis", System.currentTimeMillis());
            Global.getSettings().writeTextFileToCommon(FILE, marker.toString());
            Global.getLogger(ProbeDone.class).info(
                    "BF-PROBE|" + ProbeLog.VERSION + "|done|manifest_id=" + id + "|stages=campaign,combat");
        } catch (Throwable t) {
            written = false; // a later stage end may try again
        }
    }
}
