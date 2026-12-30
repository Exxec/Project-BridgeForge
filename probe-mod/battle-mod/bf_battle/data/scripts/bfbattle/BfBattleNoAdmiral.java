package data.scripts.bfbattle;

import com.fs.starfarer.api.combat.AdmiralAIConfig;
import com.fs.starfarer.api.combat.AdmiralAIPlugin;

/** Gives no orders, so both fleets do what the plugin told them. */
public class BfBattleNoAdmiral implements AdmiralAIPlugin {

    private final AdmiralAIConfig config = new AdmiralAIConfig();

    public void preCombat() {
    }

    public void advance(float amount) {
    }

    public AdmiralAIConfig getConfig() {
        return config;
    }
}
