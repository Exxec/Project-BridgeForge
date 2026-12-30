package data.scripts.bfbattle;

import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.combat.CollisionClass;
import com.fs.starfarer.api.combat.CombatEngineAPI;
import com.fs.starfarer.api.combat.CombatFleetManagerAPI;
import com.fs.starfarer.api.combat.EveryFrameCombatPlugin;
import com.fs.starfarer.api.combat.ShipAPI;
import com.fs.starfarer.api.combat.ShipVariantAPI;
import com.fs.starfarer.api.combat.ViewportAPI;
import com.fs.starfarer.api.fleet.FleetMemberAPI;
import com.fs.starfarer.api.fleet.FleetMemberType;
import com.fs.starfarer.api.loading.VariantSource;
import com.fs.starfarer.api.mission.FleetSide;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.function.BiConsumer;
import java.util.function.Function;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.lwjgl.util.vector.Vector2f;

/**
 * BridgeForge battles (rig only, ROADMAP-3 128.2). Reads data/config/bf_battle.json, which `bridgeforge battle-scenario` checked and
 * wrote, and plays its battles one after the other: a fleet against its own mirror image, the first ship of one side carries the
 * setting under test, or is another ship. A round is every fleet with every setting once; each round swaps the sides and starts with another setting, so a
 * run cut short leaves complete rounds. One "BF-BATTLE|BALANCE|..." line per battle, "BF-BATTLE|FAIL|..." when something could not be
 * done. Loose script: Janino, no generics, no lambdas. Public API only.
 *
 * A setting may name an adapter, a class of the tested mod's own test jar: a BiConsumer that gets the FleetMemberAPI and the
 * setting's text before the ship is made. When it is also a Function it gets the ShipAPI twice: when the ship is on the field, so it
 * can start counting (that answer is not used), and at the end, for more numbers for the line ("turned=12 uses=3").
 */
public class BfBattlePlugin implements EveryFrameCombatPlugin {

    private static final String LABEL = "battle";
    private static final float START_DISTANCE = 3000f;
    private static final float SHIP_GAP = 700f;
    private static final float AFTER_THE_END = 2f;
    private static final float WAIT_REAL_SECONDS = 4f;

    private JSONObject scenario;
    private int index = -1; // of all battles of this run
    private int planned = 0;
    private int settings = 0;
    private int fleets = 0;
    private int firstRound = 0;
    private float longestBattle = 300f;
    private float realBudget = 600f;
    private float speed = 1f;

    private final List bystanders = new ArrayList();
    private final Map placed = new HashMap(); // ShipAPI -> FleetMemberAPI
    private final BfBattleMeter[] meters = {new BfBattleMeter(), new BfBattleMeter()};
    private ShipAPI tested;
    private Object adapter;
    private float clock;
    private float overAt;
    private float testedDiedAt;
    private float longestStep;
    private float realTotal = 0f;
    private long lastNanos = 0L;
    private long lastBeat = 0L;
    private boolean ended = false;

    public void init(CombatEngineAPI engine) {
    }

    public void processInputPreCoreControls(float amount, List events) {
    }

    public void renderInWorldCoords(ViewportAPI viewport) {
    }

    public void renderInUICoords(ViewportAPI viewport) {
    }

    private static CombatEngineAPI engine() {
        return Global.getCombatEngine();
    }

    private static void log(String line) {
        Global.getLogger(BfBattlePlugin.class).info(line);
    }

    private static void duel(String kind, String detail) {
        log("BF-DUEL|" + LABEL + "|" + kind + "|" + detail);
    }

    private static void fail(String what, String why) {
        log("BF-BATTLE|FAIL|" + what + "|" + why);
    }

    private static String round(float value) {
        return String.valueOf(Math.round(value * 1000f) / 1000f);
    }

    public void advance(float amount, List events) {
        if (engine() == null || ended) {
            return;
        }
        long now = System.nanoTime();
        try {
            if (scenario == null) {
                read();
                duel("START", "battles=" + planned);
            }
            realTotal += lastNanos == 0L ? 0f : (now - lastNanos) / 1.0e9f;
            lastNanos = now;
            if (engine().isPaused()) {
                engine().setPaused(false);
            }
            // Between two battles a side has no ship: without this the game calls the battle over and every later ship goes home
            engine().setDoNotEndCombat(true);
            engine().setCombatNotOverFor(60f);
            if (now - lastBeat > 1000000000L) {
                lastBeat = now;
                duel("SECOND", "t=" + round(realTotal) + " battle=" + index + " alive=" + alive(0) + "/" + alive(1));
            }
            if (index < 0) {
                waitForStart();
            } else {
                fight();
            }
        } catch (Throwable error) {
            // The rest would be about a field nobody planned
            fail("battle-" + index, "threw " + error);
            Global.getLogger(BfBattlePlugin.class).error("BF-BATTLE battle " + index, error);
            finish();
        }
    }

    private void read() throws Exception {
        scenario = Global.getSettings().loadJSON("data/config/bf_battle.json", "bf_battle");
        settings = scenario.getJSONArray("settings").length();
        fleets = scenario.getJSONArray("fleets").length();
        firstRound = scenario.getInt("first_round");
        planned = settings * fleets * scenario.getInt("rounds");
        longestBattle = (float) scenario.getDouble("battle_seconds");
        realBudget = (float) scenario.getDouble("real_minutes") * 60f;
        speed = (float) scenario.getDouble("speed");
    }

    private int roundNumber() {
        return firstRound + index / (settings * fleets);
    }

    private JSONObject fleet() throws JSONException {
        return scenario.getJSONArray("fleets").getJSONObject((index / settings) % fleets);
    }

    private JSONObject setting() throws JSONException {
        return scenario.getJSONArray("settings").getJSONObject((index + roundNumber()) % settings);
    }

    /** The mission's own two ships cannot be left out; out of the way and on nobody's side they change nothing. */
    private void waitForStart() throws Exception {
        if (bystanders.isEmpty()) {
            Iterator ships = new ArrayList(engine().getShips()).iterator();
            while (ships.hasNext()) {
                ShipAPI ship = (ShipAPI) ships.next();
                ship.setShipAI(null);
                ship.setHoldFire(true);
                ship.setOwner(100);
                ship.setCollisionClass(CollisionClass.NONE);
                bystanders.add(ship);
            }
        }
        if (realTotal > WAIT_REAL_SECONDS) {
            next();
        }
    }

    private void fight() throws Exception {
        float step = engine().getElapsedInLastFrame();
        clock += step;
        longestStep = Math.max(longestStep, step);
        for (int i = 0; i < bystanders.size(); i++) {
            ((ShipAPI) bystanders.get(i)).getLocation().set(-8800f + 300f * i, -8800f);
        }
        ViewportAPI view = engine().getViewport();
        view.setExternalControl(true);
        view.setViewMult(5f);
        view.setCenter(new Vector2f(0f, 0f));
        if (testedDiedAt < 0f && !tested.isAlive()) {
            testedDiedAt = clock;
        }
        boolean over = alive(0) == 0 || alive(1) == 0;
        if (over && overAt < 0f) {
            overAt = clock;
        }
        if ((overAt >= 0f && clock - overAt > AFTER_THE_END) || clock > longestBattle) {
            if (result(over)) {
                next();
            } else {
                finish();
            }
        }
    }

    private static boolean fights(ShipAPI ship) {
        return ship.isAlive() && !ship.isHulk();
    }

    private int alive(int owner) {
        int count = 0;
        Iterator ships = placed.keySet().iterator();
        while (ships.hasNext()) {
            ShipAPI ship = (ShipAPI) ships.next();
            if (fights(ship) && ship.getOwner() == owner) {
                count++;
            }
        }
        return count;
    }

    /** What is left of a side: its ships' deployment points, each times its hull, of what it came with. */
    private float left(int owner) {
        float left = 0f;
        float all = 0f;
        Iterator entries = placed.entrySet().iterator();
        while (entries.hasNext()) {
            Map.Entry entry = (Map.Entry) entries.next();
            ShipAPI ship = (ShipAPI) entry.getKey();
            FleetMemberAPI member = (FleetMemberAPI) entry.getValue();
            if (member.getOwner() != owner) {
                continue;
            }
            all += member.getDeploymentPointsCost();
            if (fights(ship)) {
                left += member.getDeploymentPointsCost() * ship.getHullLevel();
            }
        }
        return all == 0f ? 0f : left / all;
    }

    private float points(int owner) {
        float all = 0f;
        Iterator members = placed.values().iterator();
        while (members.hasNext()) {
            FleetMemberAPI member = (FleetMemberAPI) members.next();
            if (member.getOwner() == owner) {
                all += member.getDeploymentPointsCost();
            }
        }
        return all;
    }

    /** Ships that left the field alive: no wreck says they were lost. */
    private int wentHome(int owner) {
        List gone = manager(owner).getRetreatedCopy();
        int count = 0;
        Iterator members = placed.values().iterator();
        while (members.hasNext()) {
            FleetMemberAPI member = (FleetMemberAPI) members.next();
            if (member.getOwner() == owner && gone.contains(member)) {
                count++;
            }
        }
        return count;
    }

    /** Log the battle; false when nobody fought, because the next ones would show nothing either. */
    private boolean result(boolean over) throws Exception {
        int us = roundNumber() % 2;
        int them = 1 - us;
        float ours = left(us);
        float theirs = left(them);
        if (meters[0].total() + meters[1].total() == 0f) {
            fail("nobody-fought", "no ship took damage in battle " + index);
            return false;
        }
        StringBuilder line = new StringBuilder();
        JSONObject values = setting().getJSONObject("values");
        Iterator keys = values.keys();
        while (keys.hasNext()) {
            String key = (String) keys.next();
            line.append(key).append('=').append(values.getString(key)).append(' ');
        }
        line.append("fleet=").append(fleet().getString("name"));
        // 0.5: both sides kept the same; 1: the side with the setting kept something and the other nothing
        line.append(" kept=").append(round(ours + theirs == 0f ? 0.5f : ours / (ours + theirs))).append(" whole=1");
        line.append(" round=").append(roundNumber()).append(" side=").append(us).append(" decided=").append(over ? 1 : 0);
        line.append(" seconds=").append(round(clock)).append(" left=").append(round(ours)).append(" enemy_left=").append(round(theirs));
        line.append(" ships=").append(alive(us)).append(" enemy_ships=").append(alive(them));
        line.append(" missile_damage=").append(round(meters[us].missiles)).append(" enemy_missile_damage=").append(round(meters[them].missiles));
        line.append(" other_damage=").append(round(meters[us].other)).append(" enemy_other_damage=").append(round(meters[them].other));
        line.append(" went_home=").append(wentHome(us)).append(" enemy_went_home=").append(wentHome(them));
        line.append(" tested_died=").append(round(testedDiedAt)).append(" longest_step=").append(round(longestStep));
        if (adapter instanceof Function) {
            line.append(' ').append(((Function) adapter).apply(tested));
        }
        // A line of its own: `balance-record` takes a number of the BALANCE line it does not know for a setting
        log("BF-BATTLE|POINTS|ours=" + round(points(us)) + " theirs=" + round(points(them)));
        log("BF-BATTLE|BALANCE|" + line);
        return true;
    }

    private void next() throws Exception {
        clear();
        index++;
        if (index >= planned || realTotal > realBudget) {
            finish();
            return;
        }
        clock = 0f;
        longestStep = 0f;
        overAt = -1f;
        testedDiedAt = -1f;
        adapter = null;
        deploy(0);
        deploy(1);
        engine().getTimeMult().modifyMult("bf_battle", speed);
    }

    private void finish() {
        ended = true;
        engine().getTimeMult().unmodify("bf_battle");
        engine().getViewport().setExternalControl(false);
        duel("END", "battles=" + Math.max(0, Math.min(index, planned)) + " planned=" + planned);
        engine().setCombatNotOverFor(0f);
        engine().setDoNotEndCombat(false);
        engine().endCombat(1f);
    }

    private static CombatFleetManagerAPI manager(int side) {
        return engine().getFleetManager(side == 0 ? FleetSide.PLAYER : FleetSide.ENEMY);
    }

    private void deploy(int side) throws Exception {
        CombatFleetManagerAPI manager = manager(side);
        manager.setSuppressDeploymentMessages(true);
        manager.setAdmiralAI(new BfBattleNoAdmiral()); // both sides attack; an admiral would call one of them back
        JSONArray ships = fleet().getJSONArray("ships");
        boolean ours = side == roundNumber() % 2;
        float up = side == 0 ? 1f : -1f;
        for (int i = 0; i < ships.length(); i++) {
            // The ship under test in the first one's place; the other side keeps its own, so every setting meets the same opponent
            String id = ours && i == 0 && setting().has("ship") ? setting().getString("ship") : ships.getString(i);
            FleetMemberAPI member = Global.getFactory().createFleetMember(FleetMemberType.SHIP, id);
            member.setShipName("BF " + side + "-" + i);
            member.setOwner(side);
            ShipVariantAPI variant = (ShipVariantAPI) member.getVariant().clone(); // Janino sees an Object
            variant.setSource(VariantSource.REFIT);
            member.setVariant(variant, false, true);
            if (ours && i == 0) {
                apply(member);
            }
            // Without a crew the game locks the controls: the ship never fires and flies home (RC8-113)
            member.getCrewComposition().addCrew(member.getNeededCrew());
            member.getRepairTracker().setCR(0.7f);
            // The first ship in the middle, the others left and right of it; the other side is the mirror image
            float x = (i % 2 == 1 ? 1f : -1f) * ((i + 1) / 2) * SHIP_GAP * up;
            ShipAPI ship = manager.spawnFleetMember(member, new Vector2f(x, -up * START_DISTANCE), side == 0 ? 90f : 270f, 0f);
            if (ship.getOwner() != side) {
                ship.setOwner(side);
            }
            if (ship.controlsLocked()) {
                fail("controls-locked", id);
            }
            ship.addListener(meters[side]);
            placed.put(ship, member);
            if (ours && i == 0) {
                tested = ship;
                if (adapter instanceof Function) {
                    ((Function) adapter).apply(ship); // on the field: what it wants to count begins here
                }
            }
        }
        manager.getTaskManager(false).setPreventFullRetreat(true);
        manager.getTaskManager(false).setFullAssault(true);
    }

    private void apply(FleetMemberAPI member) throws Exception {
        JSONObject setting = setting();
        JSONArray hullmods = setting.getJSONArray("hullmods");
        for (int i = 0; i < hullmods.length(); i++) {
            member.getVariant().addPermaMod(hullmods.getString(i));
        }
        if (setting.has("adapter")) {
            adapter = Global.getSettings().getScriptClassLoader().loadClass(setting.getString("adapter")).newInstance();
            ((BiConsumer) adapter).accept(member, setting.getString("adapter_value"));
        }
    }

    private void clear() {
        removeAll(engine().getMissiles());
        removeAll(engine().getProjectiles());
        Iterator ships = new ArrayList(engine().getShips()).iterator(); // fighters and wreck pieces too
        while (ships.hasNext()) {
            ShipAPI ship = (ShipAPI) ships.next();
            if (bystanders.contains(ship)) {
                continue;
            }
            manager(ship.getOwner() == 1 ? 1 : 0).removeDeployed(ship, true);
            engine().removeEntity(ship);
        }
        manager(0).getTaskManager(false).clearTasks();
        manager(1).getTaskManager(false).clearTasks();
        placed.clear();
        meters[0].reset();
        meters[1].reset();
    }

    private static void removeAll(List entities) {
        Iterator copy = new ArrayList(entities).iterator();
        while (copy.hasNext()) {
            engine().removeEntity((com.fs.starfarer.api.combat.CombatEntityAPI) copy.next());
        }
    }
}
