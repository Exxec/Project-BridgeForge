package data.missions.bfprobe_combat;

import com.bridgeforge.probe.BfProbeCombatPlugin;
import com.bridgeforge.probe.ProbeConfig;
import com.bridgeforge.probe.ProbeFiles;
import com.bridgeforge.probe.ProbeLog;
import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.combat.ShipHullSpecAPI;
import com.fs.starfarer.api.fleet.FleetGoal;
import com.fs.starfarer.api.fleet.FleetMemberAPI;
import com.fs.starfarer.api.fleet.FleetMemberType;
import com.fs.starfarer.api.mission.FleetSide;
import com.fs.starfarer.api.mission.MissionDefinitionAPI;
import com.fs.starfarer.api.mission.MissionDefinitionPlugin;

import java.util.Iterator;
import java.util.Map;

/**
 * Combat probe mission (roadmap P3). Loose source compiled by the game at
 * runtime, exactly like vanilla missions (see starsector-core's
 * data/missions/hornetsnest/MissionDefinition.java) -- the plan explicitly
 * allows this instead of a compiled class inside the mod jar. It only calls
 * public MissionDefinitionAPI methods; classes from our own mod jar
 * (com.bridgeforge.probe.*) are on the mod's own classpath like any other
 * mod script.
 *
 * Puts the target mod's ships (from {@link ProbeConfig}, written by
 * BridgeForge before this mission is launched) on BOTH sides, alternating
 * hulls so neither side is a pure mirror, up to a cap per side.
 */
public class MissionDefinition implements MissionDefinitionPlugin {

    private static final int DEFAULT_CAP = 30; // owner 2026-10-05 (was 12), matches probe_config

    public void defineMission(MissionDefinitionAPI api) {
        ProbeConfig config;
        try {
            config = ProbeConfig.load();
        } catch (Exception e) {
            ProbeLog.emit("combat-config", ProbeLog.STATUS_FAIL, "bf_probe_config",
                    "Could not load: " + e);
            config = new ProbeConfig();
        }

        int cap = config.combatCapPerSide > 0 ? config.combatCapPerSide : DEFAULT_CAP;

        // Faction ids are cosmetic here (fleet-panel rendering only); "hegemony"/"pirates"
        // are always-present vanilla factions, used so this never depends on the target
        // mod defining its own faction.
        api.initFleet(FleetSide.PLAYER, "hegemony", FleetGoal.ATTACK, true, 1);
        api.initFleet(FleetSide.ENEMY, "pirates", FleetGoal.ATTACK, true, 1);
        api.setFleetTagline(FleetSide.PLAYER, "BridgeForge probe side A");
        api.setFleetTagline(FleetSide.ENEMY, "BridgeForge probe side B");
        api.addBriefingItem("BridgeForge combat probe (rig only): AI-controlled, ends automatically");

        // 0.2.13 (owner request 2026-10-05): every hull fights. With 12 per side most hulls were skipped (group 1: 30
        // fought, 86 skipped); now each start of the mission fights the next slice of 2 x cap hulls, wrapping round,
        // so restarting the mission covers the whole group. The round counter lives in a common file.
        // 0.3.3: only read here. The game defines the mission again when a battle ends as well as when the next one
        // starts, so advancing here counted twice per battle and the second of two rounds fought round 1 again
        // (G1-LIVE3-0985a-20261117); the combat plugin advances the counter when a battle ends.
        int total = config.variantByHull.size();
        int perRound = 2 * cap;
        int rounds = total == 0 ? 1 : (total + perRound - 1) / perRound;
        int round = ProbeFiles.currentCombatRound() % rounds;
        int sliceStart = round * perRound;
        int sliceEnd = Math.min(total, sliceStart + perRound);
        ProbeLog.emit("combat-round", ProbeLog.STATUS_INFO, "round " + (round + 1) + " of " + rounds,
                "hulls " + (sliceStart + 1) + "-" + sliceEnd + " of " + total + (rounds > 1 ? "; restart the mission for the next round" : ""));
        int position = 0;
        int index = 0;
        int deployedA = 0;
        int deployedB = 0;
        int movingA = 0; // ships that are not stations
        int movingB = 0;
        int[] warships = new int[2];  // by side: ships the deployment window's All button takes
        int[] fitting = new int[2];   // of those, the ones that fit any side's deployment limit
        // The game compiles this loose file with Janino, which ignores generics: a for-each over
        // Map.Entry<String, String> reads as Object -> String and fails to compile (live bug
        // PRB-MISSION-02). Use a raw iterator with explicit casts, like vanilla loose scripts.
        Iterator it = config.variantByHull.entrySet().iterator();
        while (it.hasNext()) {
            Map.Entry entry = (Map.Entry) it.next();
            String hullId = (String) entry.getKey();
            String variantId = (String) entry.getValue();
            if (position < sliceStart || position >= sliceEnd) {
                position++;
                continue; // another round's slice
            }
            position++;
            FleetSide side = (index % 2 == 0) ? FleetSide.PLAYER : FleetSide.ENEMY;
            boolean sideFull = side == FleetSide.PLAYER ? deployedA >= cap : deployedB >= cap;
            if (sideFull) {
                ProbeLog.emit("combat-deploy-skip", ProbeLog.STATUS_WARN, hullId,
                        "side " + side + " already at cap " + cap);
                index++;
                continue;
            }
            try {
                FleetMemberAPI member = api.addToFleet(side, variantId, FleetMemberType.SHIP, hullId, false);
                if (isWarship(member)) {
                    int at = side == FleetSide.PLAYER ? 0 : 1;
                    warships[at]++;
                    fitting[at] += member.getDeploymentPointsCost() <= SMALLEST_LIMIT ? 1 : 0;
                }
                if (side == FleetSide.PLAYER) {
                    deployedA++;
                    movingA += isStation(hullId) ? 0 : 1;
                } else {
                    deployedB++;
                    movingB += isStation(hullId) ? 0 : 1;
                }
            } catch (Throwable t) {
                ProbeLog.emit("combat-deploy-skip", ProbeLog.STATUS_FAIL, hullId,
                        "addToFleet threw " + t.getClass().getName() + ": " + t.getMessage());
            }
            index++;
        }

        // An empty side means no fight: GRP-5 had one mod ship and no opponent, GRP-3 and sprite-only mods none
        // at all (2026-09-27). Fill an empty side with a small vanilla fleet so the combat plugin always sees a
        // battle; sized to the other side, 2 to 4 ships. Idea from Legacy of Arkgneisis's own test missions
        // (ROADMAP item 29.1). Variant ids checked in RC8 data/variants (2026-09-27).
        // 0.3.13: a side of stations only is filled too. RC10MS-20261224-G20 and RC10MS2-20261225-G20 (Scrapyard Armories): the
        // player's one ship in round 2 was a star fortress, the deployment window kept Deploy greyed out with it selected, and
        // the battle never began (ROADMAP-3 93.69). In round 1 a smaller station deployed beside other ships.
        // 0.3.17 (104.54): so is a side whose warships all cost more than its deployment limit. The window's All button takes no
        // civilian ship while a warship is unselected, and no ship dearer than the points left (javap of RC10's ui.impl.M), so
        // it selected nothing for Finis Star (265 of 194 points) beside three tankers and freighters, and the battle never began
        // (RC10X-20261226-R1G18). Once it runs, the combat plugin spawns what stayed in reserve.
        if (movingA == 0 || (warships[0] > 0 && fitting[0] == 0)) {
            fillSide(api, FleetSide.PLAYER, fillerCount(deployedB), deployedA == 0 ? NO_SHIP : movingA == 0 ? ONLY_STATIONS : NONE_FITS);
        }
        if (movingB == 0 || (warships[1] > 0 && fitting[1] == 0)) {
            fillSide(api, FleetSide.ENEMY, fillerCount(deployedA), deployedB == 0 ? NO_SHIP : movingB == 0 ? ONLY_STATIONS : NONE_FITS);
        }

        float width = 16000f;
        float height = 12000f;
        api.initMap(-width / 2f, width / 2f, -height / 2f, height / 2f);

        api.addPlugin(new BfProbeCombatPlugin(config.combatSeconds));
    }

    private static final String[] FILLER_VARIANTS = {
            "hammerhead_Balanced", "enforcer_Assault", "lasher_CS", "wolf_CS", "sunder_CS", "eagle_Assault"
    };

    private static final String NO_SHIP = "the target mod had none for this side";
    private static final String ONLY_STATIONS = "the target mod had only stations for this side";
    private static final String NONE_FITS = "no warship of the target mod fits this side's deployment limit";
    // The smaller side's share of the default battle size of 400 is never below 40% (160 of 400 in RC10X-20261226-R1G2).
    private static final float SMALLEST_LIMIT = 160f;

    /** The deployment window's own test: not civilian, or civilian with the COMBAT hint. */
    private static boolean isWarship(FleetMemberAPI member) {
        return member != null && member.getVariant() != null
                && (!member.getVariant().isCivilian() || member.getVariant().isCombat());
    }

    private static boolean isStation(String planned) {
        int mark = planned.indexOf(ProbeConfig.LOADOUT); // 0.3.15: "<hull> as <variant>"
        String hullId = mark < 0 ? planned : planned.substring(0, mark);
        try {
            return Global.getSettings().getHullSpec(hullId).getHints().contains(ShipHullSpecAPI.ShipTypeHints.STATION);
        } catch (Throwable t) {
            return false; // an unknown hull is reported by the content checks
        }
    }

    private static int fillerCount(int otherSide) {
        return Math.max(2, Math.min(4, otherSide));
    }

    private static void fillSide(MissionDefinitionAPI api, FleetSide side, int count, String why) {
        int added = 0;
        for (int i = 0; i < count; i++) {
            String variantId = FILLER_VARIANTS[i % FILLER_VARIANTS.length];
            try {
                api.addToFleet(side, variantId, FleetMemberType.SHIP, "BF filler " + (i + 1), false);
                added++;
            } catch (Throwable t) {
                ProbeLog.emit("combat-filler", ProbeLog.STATUS_WARN, variantId,
                        "addToFleet threw " + t.getClass().getName() + ": " + t.getMessage());
            }
        }
        ProbeLog.emit("combat-filler", ProbeLog.STATUS_INFO, String.valueOf(side),
                added + " vanilla ship(s) added: " + why);
    }
}
