package com.bridgeforge.probe;

import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.combat.CombatEngineAPI;
import com.fs.starfarer.api.combat.CombatFleetManagerAPI;
import com.fs.starfarer.api.combat.EveryFrameCombatPlugin;
import com.fs.starfarer.api.combat.ShipAPI;
import com.fs.starfarer.api.combat.ShipVariantAPI;
import com.fs.starfarer.api.fleet.FleetMemberAPI;
import com.fs.starfarer.api.fleet.FleetMemberType;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeMap;

/**
 * The combat half of a gene's expression checks (94.G6; see {@link GeneChecks}): a {@code combat-plugin} gene whose code acts
 * when a ship carries a hull mod ({@code triggers}) and brings in ships of its own ({@code hulls}).
 *
 * Once the probe's own ships are all in, it watches {@link #WATCH_SECONDS} with no trigger, then gives the enemy's reserves
 * a ship with one trigger at a time and counts the gene's hulls that appear in the {@link #WATCH_SECONDS} after it. Wreck pieces
 * keep their ship's hull id and carriers relaunch fighters, so neither counts, but a fighter-sized hull no ship launched does
 * (review of 0.3.7). OK needs the plugin itself seen running, one of its triggers answered with its own hulls, and none of them untriggered. A trigger answered with other ships is
 * listed, not counted.
 *
 * The two frames in which a trigger acts are not metered for the runaway guard: Navarchy of Tania's asteroid field, 210 ships
 * at once, took one frame of 3154 ms, and the guard ended the battle before the other triggers (P2G6-RC10-20261223). The slowest
 * frame after each trigger is in the detail instead.
 *
 * The trigger is a hull mod of the donor's, not the gene's, so the carrier may not define it, and the game throws
 * "Hullmod [..] not found" when it works out the stats of a ship with an unknown one (RC10 HullVariantSpec.getAllMods, javap
 * 2026-12-23). So the stats are worked out first, the id is added after, and it is taken off again on the next frame, by when
 * every combat plugin has run once. Two limits: a plugin that looks for its trigger on a timer may miss that frame (it then reads
 * as not shown), and an enemy admiral that deployed the ship within that frame would end in that Fatal, the probe's doing and
 * not the gene's.
 */
final class GeneCombatCheck {

    private static final String TRIGGER_VARIANT = "wolf_CS";
    private static final int ENEMY = 1;
    private static final float WATCH_SECONDS = 5f;

    private final JSONObject check;
    private final List<String> triggers;
    private final Set<String> hulls;
    private final Set<ShipAPI> known = new HashSet<ShipAPI>();
    private final StringBuilder results = new StringBuilder();
    private int baseline = 0;
    private int answered = 0;
    private boolean running = false;
    private int next = -1;             // -1: the baseline; else the trigger being watched
    private float since = -1f;
    private FleetMemberAPI bait;
    private boolean triggering = false;
    private long lastNanos = 0L;
    private double slowestMs = 0;
    private TreeMap<String, Integer> fresh = new TreeMap<String, Integer>();
    private TreeMap<String, Integer> others = new TreeMap<String, Integer>();
    private boolean done = false;

    private GeneCombatCheck(JSONObject check) {
        this.check = check;
        this.triggers = GeneChecks.strings(check, "triggers");
        this.hulls = new HashSet<String>(GeneChecks.strings(check, "hulls"));
    }

    static List<GeneCombatCheck> all() {
        List<GeneCombatCheck> found = new ArrayList<GeneCombatCheck>();
        try {
            for (JSONObject check : GeneChecks.ofKind("combat-plugin")) {
                found.add(new GeneCombatCheck(check));
            }
        } catch (Throwable t) {
            ProbeLog.emit(GeneChecks.CHECK, ProbeLog.STATUS_INFO, "combat", "could not read gene_checks: " + t);
        }
        return found;
    }

    /** Did this frame put a trigger in or take it out? */
    boolean triggering() {
        return triggering;
    }

    boolean isDone() {
        return done;
    }

    /** Each unpaused frame once the probe's own ships are in. True while it still watches. */
    boolean advance(CombatEngineAPI engine) {
        triggering = false;
        if (done) {
            return false;
        }
        try {
            step(engine, engine.getTotalElapsedTime(false));
        } catch (Throwable t) {
            GeneChecks.problem(check, "in combat", t);
            removeBait(engine);
            done = true;
        }
        return !done;
    }

    private void step(CombatEngineAPI engine, float now) {
        long nanos = System.nanoTime();
        slowestMs = lastNanos == 0L ? 0 : Math.max(slowestMs, (nanos - lastNanos) / 1000000.0);
        lastNanos = nanos;
        triggering = bait != null;
        removeBait(engine);
        if (since < 0f) {
            since = now;
            known.addAll(engine.getShips());
            lookForPlugin(engine);
            return;
        }
        countNew(engine);
        if (now - since < WATCH_SECONDS) {
            return;
        }
        closeWindow();
        since = now;
        next++;
        if (next >= triggers.size()) {
            report(engine, "");
            return;
        }
        addBait(engine, triggers.get(next));
    }

    private void countNew(CombatEngineAPI engine) {
        for (ShipAPI ship : engine.getShips()) {
            if (ship == null || !known.add(ship) || ship.getHullSpec() == null || ship.isHulk() || ship.isPiece()
                    || launched(ship)) {
                continue;
            }
            String hull = ship.getHullSpec().getHullId();
            TreeMap<String, Integer> counts = hulls.contains(hull) ? fresh : others;
            Integer count = counts.get(hull);
            counts.put(hull, count == null ? 1 : count + 1);
        }
    }

    /** Launched by a carrier or a drone system. Not every fighter is: Navarchy of Tania's giant asteroids are fighter-sized hulls. */
    private static boolean launched(ShipAPI ship) {
        return ship.getDroneSource() != null || ship.getWing() != null && ship.getWing().getSourceShip() != null;
    }

    private void closeWindow() {
        int total = 0;
        for (Integer count : fresh.values()) {
            total += count;
        }
        if (next < 0) {
            baseline = total;
        } else {
            answered += total > 0 ? 1 : 0;
            results.append("; ").append(triggers.get(next)).append(" -> ").append(total == 0 ? "none" : fresh.toString())
                    .append(others.isEmpty() ? "" : " and other ships " + others)
                    .append(" (slowest frame ").append(Math.round(slowestMs)).append(" ms)");
        }
        fresh = new TreeMap<String, Integer>();
        others = new TreeMap<String, Integer>();
        slowestMs = 0;
    }

    private void addBait(CombatEngineAPI engine, String trigger) {
        ShipVariantAPI variant = Global.getSettings().getVariant(TRIGGER_VARIANT).clone();
        FleetMemberAPI member = Global.getFactory().createFleetMember(FleetMemberType.SHIP, variant);
        member.updateStats();
        engine.getFleetManager(ENEMY).addToReserves(member);
        member.getVariant().addMod(trigger);
        bait = member;
        triggering = true;
    }

    private void removeBait(CombatEngineAPI engine) {
        if (bait == null) {
            return;
        }
        FleetMemberAPI member = bait;
        bait = null;
        member.getVariant().getHullMods().removeAll(triggers);
        CombatFleetManagerAPI manager = engine.getFleetManager(ENEMY);
        if (manager.getReservesCopy().contains(member)) {
            manager.removeFromReserves(member);
        }
    }

    /** When the battle ends before the check did. */
    void finish(CombatEngineAPI engine) {
        if (done) {
            return;
        }
        try {
            removeBait(engine);
            countNew(engine);
            if (since >= 0f) {
                closeWindow();
            }
            report(engine, "; the battle ended first");
        } catch (Throwable t) {
            GeneChecks.problem(check, "at the end of combat", t);
            done = true;
        }
    }

    /** Asked at the start and at the end: a plugin may remove itself once it has done its work. */
    private void lookForPlugin(CombatEngineAPI engine) {
        for (EveryFrameCombatPlugin plugin : engine.getPlugins()) {
            running |= plugin != null && plugin.getClass().getName().equals(check.optString("class"));
        }
    }

    private void report(CombatEngineAPI engine, String note) {
        done = true;
        lookForPlugin(engine);
        String detail = "triggers answered with its own hulls=" + answered + " of " + triggers.size() + "; plugin running=" + running
                + "; its hulls appearing untriggered=" + baseline + results + note;
        if (running && answered > 0 && baseline == 0) {
            GeneChecks.emit(ProbeLog.STATUS_OK, check, detail);
        } else {
            GeneChecks.emit(!running && answered == 0 && note.length() == 0 ? ProbeLog.STATUS_FAIL : ProbeLog.STATUS_INFO, check, detail);
        }
    }
}
