package com.bridgeforge.probe;

import com.fs.starfarer.api.Global;
import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * Probe 0.3.7 (ROADMAP-3 94.G6): the expression checks of the genes under test, config {@code gene_checks: [CHECK, ...]}, which
 * {@code gene boot stage} derives from the gene manifest (bridgeforge/genome/expression.py). Each CHECK has a {@code ref}
 * ({@code <kind>:<id>}); the other keys depend on the kind. {@link GeneExpressionProbe} does the campaign kinds,
 * {@link GeneCombatCheck} the combat ones.
 *
 * Every line is {@code BF-PROBE|ver|gene-expression|STATUS|<ref>|detail}: OK, the effect was seen; FAIL, the game contradicts
 * the gene; INFO, looked at but not shown. BridgeForge judges them (they never decide a boot's own verdict).
 */
final class GeneChecks {

    static final String CHECK = "gene-expression";

    private GeneChecks() {
    }

    static List<JSONObject> ofKind(String kind) throws Exception {
        List<JSONObject> found = new ArrayList<JSONObject>();
        if (!Global.getSettings().fileExistsInCommon(ProbeFiles.CONFIG)) {
            return found;
        }
        JSONObject root = new JSONObject(Global.getSettings().readTextFileFromCommon(ProbeFiles.CONFIG));
        JSONArray checks = root.optJSONArray("gene_checks");
        for (int i = 0; checks != null && i < checks.length(); i++) {
            JSONObject check = checks.optJSONObject(i);
            if (check != null && check.optString("ref").startsWith(kind + ":")) {
                found.add(check);
            }
        }
        return found;
    }

    static String id(JSONObject check) {
        String ref = check.optString("ref");
        return ref.substring(ref.indexOf(':') + 1);
    }

    static List<String> strings(JSONObject check, String key) {
        List<String> values = new ArrayList<String>();
        JSONArray array = check.optJSONArray(key);
        for (int i = 0; array != null && i < array.length(); i++) {
            values.add(array.optString(i));
        }
        return values;
    }

    static void emit(String status, JSONObject check, String detail) {
        ProbeLog.emit(CHECK, status, check.optString("ref"), detail);
    }

    static void problem(JSONObject check, String when, Throwable t) {
        emit(ProbeLog.STATUS_INFO, check, "the probe could not look (" + when + "): " + t.getClass().getName() + ": " + t.getMessage());
    }
}
