package com.bridgeforge.probe;

import com.fs.starfarer.api.characters.PersonAPI;
import com.fs.starfarer.api.combat.BaseEveryFrameCombatPlugin;
import com.fs.starfarer.api.combat.CombatEngineAPI;
import com.fs.starfarer.api.combat.ShipAPI;
import com.fs.starfarer.api.fleet.FleetMemberAPI;
import com.fs.starfarer.api.input.InputEventAPI;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * Combat-side half of the probe (mission {@code bfprobe_combat}): logs
 * deployment and a captain-personality check for every ship, lets AI fight
 * for {@code combat_seconds} (from {@link ProbeConfig}), then ends combat.
 *
 * The mission itself (loose {@code data/missions/bfprobe_combat/
 * MissionDefinition.java}, compiled by the game like any vanilla mission)
 * builds the fleets from the probe config and adds this plugin via
 * {@code MissionDefinitionAPI.addPlugin}.
 */
public class BfProbeCombatPlugin extends BaseEveryFrameCombatPlugin {

    private final float combatSeconds;
    // Ships spawn after init() (the first live run logged START/END and no ships at all), so each
    // ship is logged the first time advance() sees it, which also catches reinforcements.
    private final Set<ShipAPI> loggedShips = new HashSet<ShipAPI>();
    private boolean ended = false;
    private final CombatUse use = new CombatUse();  // 0.3.14 (93.10)
    private List<GeneHullCheck> hullChecks = new ArrayList<GeneHullCheck>();  // 0.3.9 (94.G7)
    private List<GeneCombatCheck> geneChecks = new ArrayList<GeneCombatCheck>();  // 0.3.7 (94.G6)

    public BfProbeCombatPlugin(float combatSeconds) {
        this.combatSeconds = combatSeconds;
    }

    @Override
    public void init(CombatEngineAPI engine) {
        ProbeLog.start("combat");
        geneChecks = GeneCombatCheck.all();
        hullChecks = GeneHullCheck.all();
        raiseDeploymentLimits(engine, "init");
    }

    // 0.3.5 (ROADMAP-3 93.67): every planned hull must fight, but a battle deploys only up to each side's deployment limit and
    // the rest wait in reserve. P034-BULTACH-20261122 put 60 hulls in a round and 34 deployed, all in the first 1.6 s; the
    // battle ended at combatSeconds with ships still in reserve. So each side's limit is raised past any fleet the probe builds,
    // through CombatFleetManagerAPI.modifyFlatMax(String, int) (javap of RC7's starfarer.api.jar 2026-11-22): at init, before
    // the opening deployment, and again when both sides are first seen. Each raise is logged with the side's strength and
    // reserves, so the next live run shows which one brought the reserves in.
    private static final String LIMIT_SOURCE = "bf_probe_deploy_all";
    private static final int LIMIT_BONUS = 100000;
    private boolean limitsRaisedInBattle = false;

    // Review of 0.3.5: an exception escaping a combat plugin is a Fatal dialog (SK13-1), and one in finish() would leave the
    // battle running with no END, so both helpers catch everything and log it, as trackLaunches does.
    private static void raiseDeploymentLimits(CombatEngineAPI engine, String when) {
        for (int owner = 0; owner <= 1; owner++) {
            try {
                com.fs.starfarer.api.combat.CombatFleetManagerAPI manager = engine == null ? null : engine.getFleetManager(owner);
                if (manager == null) {
                    ProbeLog.emit("combat-deploy-limit", ProbeLog.STATUS_WARN, "owner=" + owner, "at " + when + ": no fleet manager");
                    continue;
                }
                int before = manager.getMaxStrength();
                manager.modifyFlatMax(LIMIT_SOURCE, LIMIT_BONUS);  // keyed by source: a second call replaces the first
                List<FleetMemberAPI> reserves = manager.getReservesCopy();
                ProbeLog.emit("combat-deploy-limit", ProbeLog.STATUS_INFO, "owner=" + owner,
                        "at " + when + ": max " + before + " -> " + manager.getMaxStrength() + " curr=" + manager.getCurrStrength()
                                + " reserves=" + (reserves == null ? 0 : reserves.size()));
            } catch (Throwable t) {
                ProbeLog.emit("combat-deploy-limit", ProbeLog.STATUS_WARN, "owner=" + owner,
                        "at " + when + ": " + t.getClass().getName() + ": " + t.getMessage());
            }
        }
    }

    // 0.3.6 (ROADMAP-3 93.67): P035-BULTACH-20261122 deployed 59 of 108 planned hulls. The raise above did not last (the
    // both-sides-seen line read the original maximum again), so the probe puts what is still in reserve into the battle itself,
    // SPAWN_AFTER_SECONDS after both sides are first seen, once the opening deployment is done. CombatFleetManagerAPI
    // .spawnFleetMember(FleetMemberAPI, Vector2f, float, float), removeFromReserves(FleetMemberAPI) and CombatEngineAPI
    // .getMapWidth()/getMapHeight(): javap of RC7's starfarer.api.jar 2026-11-23. Each side's ships go in a spread line on its own
    // half of the map (the player's side below the centre, facing up). A member still in reserve after its spawn is removed by
    // the probe, so it cannot deploy twice; the line counts how many that took.
    // Review of 0.3.6: about 50 spawns in one frame could stall past RUNAWAY_FRAME_MS and end the round as a runaway, so the
    // spawns are planned once and made SPAWN_PER_FRAME at a time, and a spawn frame is not metered as a slow frame. A member
    // whose spawn returned null stays in reserve and is named.
    private static final float SPAWN_AFTER_SECONDS = 5f;
    private static final int SPAWN_PER_FRAME = 4;
    private static final float SPAWN_DEPTH = 0.3f;     // of the map height from the centre
    private static final float SPAWN_SPREAD = 0.8f;    // of the map width the line spans
    private float bothSeenAt = -1f;
    private boolean spawnPlanned = false;
    private final List<PendingSpawn> pendingSpawns = new ArrayList<PendingSpawn>();
    private final int[] spawnedBySide = new int[2];
    private final int[] removedBySide = new int[2];
    private final StringBuilder[] failedBySide = {new StringBuilder(), new StringBuilder()};

    private static final class PendingSpawn {
        final int owner;
        final FleetMemberAPI member;
        final float x;
        final float y;
        final float facing;

        PendingSpawn(int owner, FleetMemberAPI member, float x, float y, float facing) {
            this.owner = owner;
            this.member = member;
            this.x = x;
            this.y = y;
            this.facing = facing;
        }
    }

    private void planSpawns(CombatEngineAPI engine) {
        for (int owner = 0; owner <= 1; owner++) {
            try {
                com.fs.starfarer.api.combat.CombatFleetManagerAPI manager = engine.getFleetManager(owner);
                List<FleetMemberAPI> reserves = manager == null ? null : manager.getReservesCopy();
                int count = reserves == null ? 0 : reserves.size();
                if (count == 0) {
                    ProbeLog.emit("combat-reserves-spawn", ProbeLog.STATUS_INFO, "owner=" + owner, "none in reserve");
                    continue;
                }
                float width = engine.getMapWidth();
                float y = (owner == 0 ? -1f : 1f) * engine.getMapHeight() * SPAWN_DEPTH;
                float facing = owner == 0 ? 90f : 270f;
                float firstX = 0f;
                for (int i = 0; i < count; i++) {
                    float x = width * SPAWN_SPREAD * ((i + 0.5f) / count - 0.5f);
                    firstX = i == 0 ? x : firstX;
                    pendingSpawns.add(new PendingSpawn(owner, reserves.get(i), x, y, facing));
                }
                ProbeLog.emit("combat-reserves-spawn", ProbeLog.STATUS_INFO, "owner=" + owner,
                        "planned " + count + " from (" + Math.round(firstX) + "," + Math.round(y) + ") facing " + Math.round(facing)
                                + " max=" + manager.getMaxStrength());
            } catch (Throwable t) {
                ProbeLog.emit("combat-reserves-spawn", ProbeLog.STATUS_WARN, "owner=" + owner, t.getClass().getName() + ": " + t.getMessage());
            }
        }
    }

    private void spawnSome(CombatEngineAPI engine) {
        for (int made = 0; made < SPAWN_PER_FRAME && !pendingSpawns.isEmpty(); made++) {
            PendingSpawn next = pendingSpawns.remove(0);
            try {
                com.fs.starfarer.api.combat.CombatFleetManagerAPI manager = engine.getFleetManager(next.owner);
                if (manager.spawnFleetMember(next.member, new org.lwjgl.util.vector.Vector2f(next.x, next.y), next.facing, 0f) == null) {
                    StringBuilder failed = failedBySide[next.owner];
                    failed.append(failed.length() == 0 ? "" : ",").append(next.member == null ? "?" : next.member.getHullId());
                    continue;  // left in reserve: the end line names it
                }
                spawnedBySide[next.owner]++;
                List<FleetMemberAPI> now = manager.getReservesCopy();
                if (now != null && now.contains(next.member)) {
                    manager.removeFromReserves(next.member);
                    removedBySide[next.owner]++;
                }
            } catch (Throwable t) {
                ProbeLog.emit("combat-reserves-spawn", ProbeLog.STATUS_WARN, "owner=" + next.owner, t.getClass().getName() + ": " + t.getMessage());
            }
        }
        lastNanos = 0L;  // a spawn frame is not a slow frame
        if (pendingSpawns.isEmpty()) {
            for (int owner = 0; owner <= 1; owner++) {
                String failed = failedBySide[owner].length() == 0 ? "" : "; spawn returned null for " + failedBySide[owner];
                ProbeLog.emit("combat-reserves-spawn", failed.isEmpty() ? ProbeLog.STATUS_INFO : ProbeLog.STATUS_WARN, "owner=" + owner,
                        "spawned " + spawnedBySide[owner] + "; removed from reserves by the probe " + removedBySide[owner] + failed);
            }
        }
    }

    /** Each side's reserves when the battle ends, by hull id: planned hulls that never deployed (93.67). */
    private static void reportReserves(CombatEngineAPI engine) {
        for (int owner = 0; owner <= 1; owner++) {
            try {
                com.fs.starfarer.api.combat.CombatFleetManagerAPI manager = engine.getFleetManager(owner);
                List<FleetMemberAPI> reserves = manager == null ? null : manager.getReservesCopy();
                StringBuilder hulls = new StringBuilder();
                if (reserves != null) {
                    for (FleetMemberAPI member : reserves) {
                        hulls.append(hulls.length() == 0 ? "" : ",").append(member == null ? "?" : member.getHullId());
                    }
                }
                String max = manager == null ? "" : " max=" + manager.getMaxStrength();  // 0.3.6: the limit at the end, too
                ProbeLog.emit("combat-reserves", hulls.length() == 0 ? ProbeLog.STATUS_INFO : ProbeLog.STATUS_WARN, "owner=" + owner,
                        (hulls.length() == 0 ? "none left" : "never deployed: " + hulls) + max);
            } catch (Throwable t) {
                ProbeLog.emit("combat-reserves", ProbeLog.STATUS_WARN, "owner=" + owner, t.getClass().getName() + ": " + t.getMessage());
            }
        }
    }

    private void logNewShips(CombatEngineAPI engine) {
        for (ShipAPI ship : engine.getShips()) {
            // 0.2.24: wreck fragments are hulks from birth; logging each one wrote thousands of lines when SEEKER's Bone-Breaker
            // re-ran its death effect every frame (RC8-27), so only ships first seen alive are logged.
            if (ship == null || ship.isFighter() || ship.isHulk() || !loggedShips.add(ship)) {
                continue;
            }
            String hullId = ship.getHullSpec() != null ? ship.getHullSpec().getHullId() : "?";
            ProbeExercised.combatShip(ship.getHullSpec());
            ProbeLog.emit("combat-deployment", ProbeLog.STATUS_INFO, ship.getName(),
                    "hull=" + hullId + " owner=" + ship.getOwner());
            PersonAPI captain = ship.getCaptain();
            if (captain != null && captain.getPersonalityAPI() == null) {
                ProbeLog.emit("combat-captain-personality", ProbeLog.STATUS_WARN, ship.getName(),
                        "hull=" + hullId + " captain has a null personality (SK-13 class)");
            }
        }
    }

    // 0.2.23: how many drones and fighter wings each ship had out at once. The Yellowjackets live run (2026-10-11) had only the
    // owner's word that the Colony's drones launched; the log had no record of it. ShipAPI.getDeployedDrones() and
    // getAllWings() checked with javap on RC8's starfarer.api.jar, 2026-10-11.
    private final java.util.Map<ShipAPI, int[]> launches = new java.util.LinkedHashMap<ShipAPI, int[]>();

    private void trackLaunches() {
        try {
            for (ShipAPI ship : loggedShips) {
                if (ship == null) {
                    continue;
                }
                List<ShipAPI> drones = ship.getDeployedDrones();
                List<?> wings = ship.getAllWings();
                int[] seen = launches.get(ship);
                if (seen == null) {
                    seen = new int[2];
                    launches.put(ship, seen);
                }
                seen[0] = Math.max(seen[0], drones == null ? 0 : drones.size());
                seen[1] = Math.max(seen[1], wings == null ? 0 : wings.size());
            }
        } catch (Throwable t) {
            // the probe never stops combat over a launch count
        }
    }

    // 0.3.12 (ROADMAP-3 93.11): which AI flew the ships. DIAG-AITW-SEEKER-0985a-20261224 ran clean with AI Tweaks enabled, and
    // nothing in the log showed that its AI had flown a single ship. ShipAPI.getShipAI() gives the game's own BasicShipAI, or
    // Ship$ShipAIWrapper around an AI a mod supplied that is not one of the game's AI classes (Ship.setShipAI, javap of RC10
    // 2026-12-24). The last AI seen counts, since a ship may be given another in battle.
    private final java.util.Map<ShipAPI, String> flownBy = new java.util.LinkedHashMap<ShipAPI, String>();

    private void trackShipAI() {
        for (ShipAPI ship : loggedShips) {
            try {
                Object ai = ship == null ? null : ship.getShipAI();
                if (ai != null) {
                    flownBy.put(ship, ai.getClass().getName());
                }
            } catch (Throwable t) {
                // the probe never stops combat over an AI's name, and one ship's fault does not hide the others
            }
        }
    }

    // 0.3.13 (ROADMAP-3 93.11): what became of a parent ship's modules. RC10MS-20261224-G10 (Epta Consortium) logged the Proelefsi in
    // battle and none of the four modules its variant lists, and nothing said whether the game never built them, built them as wrecks
    // (logNewShips skips a hulk) or the variant had lost them. ShipVariantAPI.getStationModules() and ShipAPI.getChildModulesCopy()
    // checked with javap on RC10's starfarer.api.jar, 2026-12-25. Per parent: the modules its fleet member's variant and its own
    // variant list when first seen, the most built at once, the most of those that were wrecks, and the most fought (alive).
    private final java.util.Map<ShipAPI, int[]> modules = new java.util.LinkedHashMap<ShipAPI, int[]>();

    private static int listedModules(com.fs.starfarer.api.combat.ShipVariantAPI variant) {
        return variant == null || variant.getStationModules() == null ? 0 : variant.getStationModules().size();
    }

    private void trackModules() {
        for (ShipAPI ship : loggedShips) {
            try {
                if (ship == null || ship.isStationModule()) {
                    continue;
                }
                int[] seen = modules.get(ship);
                if (seen == null) {
                    seen = new int[] {ship.getFleetMember() == null ? 0 : listedModules(ship.getFleetMember().getVariant()),
                            listedModules(ship.getVariant()), 0, 0, 0};
                    modules.put(ship, seen);
                }
                if (seen[0] + seen[1] == 0) {
                    continue;
                }
                int built = 0;
                int wrecks = 0;
                for (ShipAPI module : ship.getChildModulesCopy()) {
                    built++;
                    wrecks += module.isHulk() ? 1 : 0;
                }
                seen[2] = Math.max(seen[2], built);
                seen[3] = Math.max(seen[3], wrecks);
                seen[4] = Math.max(seen[4], built - wrecks);
            } catch (Throwable t) {
                // the probe never stops combat over a module count, and one ship's fault does not hide the others
            }
        }
    }

    private void reportModules() {
        for (java.util.Map.Entry<ShipAPI, int[]> entry : modules.entrySet()) {
            int[] seen = entry.getValue();
            int listed = Math.max(seen[0], seen[1]);
            if (listed == 0) {
                continue;
            }
            ShipAPI ship = entry.getKey();
            String hullId = ship.getHullSpec() != null ? ship.getHullSpec().getHullId() : "?";
            String variantId = ship.getVariant() != null ? ship.getVariant().getHullVariantId() : "?";
            ProbeLog.emit("combat-modules", seen[4] < listed ? ProbeLog.STATUS_WARN : ProbeLog.STATUS_INFO, hullId,
                    "fought=" + seen[4] + " of listed=" + listed + " (fleet member " + seen[0] + ", ship " + seen[1] + ") built=" + seen[2]
                            + " wrecks=" + seen[3] + " variant=" + variantId + " owner=" + ship.getOwner());
        }
    }

    private void reportShipAI() {
        java.util.Map<String, Integer> counts = new java.util.TreeMap<String, Integer>();
        for (String name : flownBy.values()) {
            Integer seen = counts.get(name);
            counts.put(name, seen == null ? 1 : seen + 1);
        }
        StringBuilder text = new StringBuilder();
        for (java.util.Map.Entry<String, Integer> entry : counts.entrySet()) {
            text.append(text.length() == 0 ? "" : ", ").append(entry.getKey()).append("=").append(entry.getValue());
        }
        ProbeLog.emit("combat-ai", ProbeLog.STATUS_INFO, "combat",
                (text.length() == 0 ? "no ship had an AI" : text.toString()) + "; without one=" + (loggedShips.size() - flownBy.size()));
    }

    private void reportLaunches() {
        boolean any = false;
        for (java.util.Map.Entry<ShipAPI, int[]> entry : launches.entrySet()) {
            int[] seen = entry.getValue();
            if (seen[0] + seen[1] > 0) {
                any = true;
                ShipAPI ship = entry.getKey();
                String hullId = ship.getHullSpec() != null ? ship.getHullSpec().getHullId() : "?";
                ProbeLog.emit("combat-launch", ProbeLog.STATUS_INFO, hullId,
                        "most drones out at once=" + seen[0] + " most fighter wings out at once=" + seen[1] + " owner=" + ship.getOwner());
            }
        }
        if (!any) {
            ProbeLog.emit("combat-launch", ProbeLog.STATUS_INFO, "none", "no ship had a drone or fighter wing out");
        }
    }

    // 0.2.24: the duel meter (probe-group duel) in every probe combat. A runaway field (2,388 wreck hulks and 8 s frames after one
    // SEEKER Bone-Breaker kill, RC8-27) was only seen by a person watching; now the log says so and the combat is ended early.
    static final int RUNAWAY_HULKS = 400;
    static final double RUNAWAY_FRAME_MS = 2000.0;
    // 0.3.16 (ROADMAP-3 93.30): one slow frame is a load, not a runaway. Navarchy of Tania's hidden fleets bring 245 asteroid fighters with them,
    // and the first frame of RC10HIDA-20261225-G16 took 5267 ms; the guard ended that battle at t=0. In a real runaway (RC8-27) every frame
    // is slow, and its wrecks pass RUNAWAY_HULKS besides.
    static final int RUNAWAY_SLOW_FRAMES = 3;
    private int slowInARow = 0;
    private boolean slowSaid = false;
    private long lastNanos = 0L;
    private double worstFrameMs = 0;
    private double sumFrameMs = 0;
    private int frames = 0;
    private int peakHulks = 0;
    private int peakShips = 0;
    private boolean runaway = false;

    private void meter(CombatEngineAPI engine) {
        long now = System.nanoTime();
        if (lastNanos != 0L) {
            double ms = (now - lastNanos) / 1000000.0;
            frames++;
            sumFrameMs += ms;
            worstFrameMs = Math.max(worstFrameMs, ms);
            slowInARow = ms >= RUNAWAY_FRAME_MS ? slowInARow + 1 : 0;
            if (slowInARow == 1 && !slowSaid) {
                slowSaid = true;
                ProbeLog.emit("combat-perf", ProbeLog.STATUS_WARN, "slow-frame", "one frame took " + Math.round(ms) + " ms at t="
                        + Math.round(engine.getTotalElapsedTime(false)) + "s with " + engine.getShips().size() + " ships; the battle goes on");
            }
        }
        lastNanos = now;
        int hulks = 0;
        List<ShipAPI> ships = engine.getShips();
        for (int i = 0; i < ships.size(); i++) {
            if (ships.get(i).isHulk()) {
                hulks++;
            }
        }
        peakHulks = Math.max(peakHulks, hulks);
        peakShips = Math.max(peakShips, ships.size());
        if (!runaway && (hulks >= RUNAWAY_HULKS || slowInARow >= RUNAWAY_SLOW_FRAMES)) {
            runaway = true;
            ProbeLog.emit("combat-perf", ProbeLog.STATUS_FAIL, "runaway",
                    "hulks=" + hulks + " ships=" + ships.size() + " worstFrameMs=" + Math.round(worstFrameMs)
                            + " at t=" + Math.round(engine.getTotalElapsedTime(false)) + "s; a hull mod may repeat a death effect on its wreck (RC8-27)");
        }
    }

    // 0.3.4 (ROADMAP-3 96.13): when one side has no ships left, or the engine says combat is over (CombatEngineAPI.isCombatOver(),
    // javap of RC7's starfarer.api.jar 2026-11-22), the END lines are written at once: P962SA2-LIVE-0985a-20261119's one frigate
    // won early, the game closed the battle and the probe wrote none of them. Every battle still ends at combatSeconds of
    // running combat (93.49's stall was the harness's short wait, fixed by 93.62, not a battle that could not end).

    /** "player=a,b enemy=c": the hull ids still alive per side (owner 0 is the player's side, 1 the enemy's). */
    private static String aliveBySide(CombatEngineAPI engine, int[] counts) {
        StringBuilder player = new StringBuilder();
        StringBuilder enemy = new StringBuilder();
        for (ShipAPI ship : engine.getShips()) {
            if (ship == null || ship.isFighter() || ship.isHulk() || ship.getHullSpec() == null) {
                continue;
            }
            int owner = ship.getOwner();
            if (owner == 0 || owner == 1) {
                StringBuilder side = owner == 0 ? player : enemy;
                side.append(side.length() == 0 ? "" : ",").append(ship.getHullSpec().getHullId());
                counts[owner]++;
            }
        }
        return "player=" + (player.length() == 0 ? "none" : player) + " enemy=" + (enemy.length() == 0 ? "none" : enemy);
    }

    // Review of 0.3.4: ships appear one per frame (SR6-LIVE-0985a-20261117 logged them about 20 ms apart, owner 0 first), so on
    // the first frame with a ship the other side has none. A side counts as wiped only once BOTH sides have had a live ship, and
    // only when that side has nothing left in reserve (CombatFleetManagerAPI.getReservesCopy(), javap of RC7 2026-11-22):
    // ships beyond the deployment limit come in later. The engine's own end needs both sides seen as well, since a mission
    // opens paused on its deployment screen.
    private boolean seenPlayer = false;
    private boolean seenEnemy = false;

    private boolean bothSidesSeen(int[] counts) {
        seenPlayer |= counts[0] > 0;
        seenEnemy |= counts[1] > 0;
        return seenPlayer && seenEnemy;
    }

    private static boolean noReserves(CombatEngineAPI engine, int owner) {
        com.fs.starfarer.api.combat.CombatFleetManagerAPI manager = engine.getFleetManager(owner);
        return manager == null || manager.getReservesCopy() == null || manager.getReservesCopy().isEmpty();
    }

    /** Why the battle should end now, or null: a runaway field, the configured time, a side wiped out with no reserves. */
    private String endReason(CombatEngineAPI engine) {
        if (runaway) {
            return "runaway";
        }
        if (engine.getTotalElapsedTime(false) >= combatSeconds) {
            return "time";
        }
        int[] counts = new int[2];
        aliveBySide(engine, counts);
        if (!bothSidesSeen(counts)) {
            return null;
        }
        if (geneChecksWaiting()) {
            return null;  // 0.3.7: a side with no ships left does not cut a gene's check short; the time limit still does
        }
        boolean playerWiped = counts[0] == 0 && noReserves(engine, 0);
        boolean enemyWiped = counts[1] == 0 && noReserves(engine, 1);
        return playerWiped || enemyWiped ? "side-wiped" : null;
    }

    private boolean geneChecksWaiting() {
        for (GeneCombatCheck check : geneChecks) {
            if (!check.isDone()) {
                return true;
            }
        }
        return false;
    }

    /** One gene at a time, so one gene's ships are never counted for another. */
    private void advanceGeneChecks(CombatEngineAPI engine) {
        for (GeneCombatCheck check : geneChecks) {
            boolean waiting = check.advance(engine);
            if (check.triggering()) {
                lastNanos = 0L;  // what a trigger brings in may take one long frame, as the probe's own spawns do; not a runaway
            }
            if (waiting) {
                return;
            }
        }
    }

    private void finish(CombatEngineAPI engine, String reason) {
        ended = true;
        for (GeneCombatCheck check : geneChecks) {
            check.finish(engine);
        }
        for (GeneHullCheck check : hullChecks) {
            check.finish();
        }
        logNewShips(engine);  // review of 0.3.5: a ship first seen on the last frame still gets its deployment line
        trackShipAI();
        trackModules();
        use.watch(engine);
        ProbeLog.emit("combat-perf", runaway ? ProbeLog.STATUS_WARN : ProbeLog.STATUS_INFO, "combat",
                "frames=" + frames + " avgFrameMs=" + (frames == 0 ? 0 : Math.round(sumFrameMs / frames * 10) / 10.0)
                        + " worstFrameMs=" + Math.round(worstFrameMs) + " peakHulks=" + peakHulks + " peakShips=" + peakShips);
        reportLaunches();
        reportShipAI();
        reportModules();
        use.report();
        reportReserves(engine);
        ProbeLog.emit("combat-summary", ProbeLog.STATUS_INFO, "combat", "ships logged=" + loggedShips.size());
        // Why the battle ended and who was left (96.13): a side wiped out or the engine's own end is a battle won early.
        ProbeLog.emit("combat-end", runaway ? ProbeLog.STATUS_WARN : ProbeLog.STATUS_INFO, reason,
                "t=" + Math.round(engine.getTotalElapsedTime(false)) + "s " + aliveBySide(engine, new int[2]));
        ProbeLog.end("combat");
        ProbeDone.combatEnded();
        if (!"engine-ended".equals(reason)) {
            engine.endCombat(0f);
        }
    }

    @Override
    public void advance(float amount, List<InputEventAPI> events) {
        if (ended) {
            return;
        }
        com.fs.starfarer.api.combat.CombatEngineAPI engine = com.fs.starfarer.api.Global.getCombatEngine();
        if (engine == null) {
            return;
        }
        if (seenPlayer && seenEnemy && engine.isCombatOver()) {  // 96.13: the game ended it, maybe paused on its own end screen
            finish(engine, "engine-ended");
            return;
        }
        if (engine.isPaused()) {
            lastNanos = 0L; // a pause is not a slow frame
            return;
        }
        meter(engine);
        logNewShips(engine);
        trackLaunches();
        trackShipAI();
        trackModules();
        use.watch(engine);
        for (GeneHullCheck check : hullChecks) {
            check.watch(engine);
        }
        String reason = endReason(engine);
        if (reason != null) {
            finish(engine, reason);
            return;
        }
        if (!limitsRaisedInBattle && seenPlayer && seenEnemy) {
            limitsRaisedInBattle = true;
            bothSeenAt = engine.getTotalElapsedTime(false);
            raiseDeploymentLimits(engine, "both sides seen");
        }
        if (!spawnPlanned && bothSeenAt >= 0f && engine.getTotalElapsedTime(false) - bothSeenAt >= SPAWN_AFTER_SECONDS) {
            spawnPlanned = true;
            planSpawns(engine);
        }
        if (!pendingSpawns.isEmpty()) {
            spawnSome(engine);
        } else if (spawnPlanned) {
            advanceGeneChecks(engine);
        }
    }
}
