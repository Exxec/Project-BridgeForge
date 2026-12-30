package data.scripts.bfbattle;

import com.fs.starfarer.api.combat.CombatEntityAPI;
import com.fs.starfarer.api.combat.DamageAPI;
import com.fs.starfarer.api.combat.MissileAPI;
import com.fs.starfarer.api.combat.listeners.DamageTakenModifier;

import org.lwjgl.util.vector.Vector2f;

/** Adds up what one side's ships were hit with, before shields and armour: missiles, and everything else, beams too. Changes nothing. */
public class BfBattleMeter implements DamageTakenModifier {

    float missiles = 0f;
    float other = 0f;

    public String modifyDamageTaken(Object source, CombatEntityAPI target, DamageAPI damage, Vector2f point, boolean shieldHit) {
        if (source instanceof MissileAPI) {
            missiles += damage.getDamage();
        } else {
            other += damage.isDps() ? damage.getDamage() * damage.getDpsDuration() : damage.getDamage(); // a beam hits every frame
        }
        return null;
    }

    float total() {
        return missiles + other;
    }

    void reset() {
        missiles = 0f;
        other = 0f;
    }
}
