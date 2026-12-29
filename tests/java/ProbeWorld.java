package com.bridgeforge.probe;

import com.fs.starfarer.api.EveryFrameScript;
import com.fs.starfarer.api.FactoryAPI;
import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.ModSpecAPI;
import com.fs.starfarer.api.SettingsAPI;
import com.fs.starfarer.api.campaign.*;
import com.fs.starfarer.api.campaign.econ.EconomyAPI;
import com.fs.starfarer.api.campaign.rules.MemoryAPI;
import com.fs.starfarer.api.combat.HullModEffect;
import com.fs.starfarer.api.combat.ShipHullSpecAPI;
import com.fs.starfarer.api.combat.ShipVariantAPI;
import com.fs.starfarer.api.fleet.FleetMemberAPI;
import com.fs.starfarer.api.fleet.FleetMemberStatusAPI;
import com.fs.starfarer.api.loading.HullModSpecAPI;
import java.lang.reflect.*;
import java.util.*;

/**
 * A made-up campaign for the probe's own classes (106.3 area 8): the game's interfaces are proxies that answer what the scenario
 * put in and nothing else. Compiled and run by tests/test_review_106_3_area8.py with the core's jars; args: the scenario's name.
 */
public final class ProbeWorld {

    interface Fn {
        Object call(Object[] args) throws Throwable;
    }

    static final Map<String, String> COMMON = new HashMap<String, String>();
    static final Map<String, Object> MEMORY = new HashMap<String, Object>();
    static final List<Object> SYSTEMS = new ArrayList<Object>();
    static final List<Object> MEMBERS = new ArrayList<Object>();
    static final List<Object> HULLMODS = new ArrayList<Object>();
    static final Map<String, Object> FACTIONS = new HashMap<String, Object>();
    static final Map<String, Float> CARGO = new HashMap<String, Float>();
    static final List<EveryFrameScript> SCRIPTS = new ArrayList<EveryFrameScript>();
    static float day = 0f;
    static int made = 0;

    /** `answers`: method name, Fn or value, ... An unnamed method gives an empty list or set, null, false or 0. */
    @SuppressWarnings("unchecked")
    static <T> T fake(Class<T> type, Object... answers) {
        final Map<String, Object> known = new HashMap<String, Object>();
        for (int i = 0; i < answers.length; i += 2) {
            known.put((String) answers[i], answers[i + 1]);
        }
        return (T) Proxy.newProxyInstance(ProbeWorld.class.getClassLoader(), new Class<?>[] {type}, (proxy, method, args) -> {
            String name = method.getName();
            if (known.containsKey(name)) {
                Object answer = known.get(name);
                return answer instanceof Fn ? ((Fn) answer).call(args) : answer;
            }
            if (method.getDeclaringClass() == Object.class) {
                return "equals".equals(name) ? (Object) (proxy == args[0]) : "hashCode".equals(name) ? (Object) System.identityHashCode(proxy) : type.getSimpleName();
            }
            Class<?> r = method.getReturnType();
            if (r == List.class || r == Collection.class) {
                return new ArrayList<Object>();
            }
            if (r == Set.class) {
                return new HashSet<Object>();
            }
            return r.isPrimitive() && r != void.class ? Array.get(Array.newInstance(r, 1), 0) : null;
        });
    }

    static <T> T entity(Class<T> type, String id, String... tags) {
        final List<String> has = Arrays.asList(tags);
        return fake(type, "getId", id, "hasTag", (Fn) a -> has.contains(a[0]));
    }

    static StarSystemAPI system(String id, final List<Object> entities) {
        return fake(StarSystemAPI.class, "getId", id, "getBaseName", id, "getName", id + " Star System", "getAllEntities", entities);
    }

    static final FactoryAPI FACTORY = fake(FactoryAPI.class, "createFleetMember", (Fn) a -> {
        final String id = "made-" + (++made);
        return fake(FleetMemberAPI.class, "getId", id, "getVariant", a[1]);
    });

    static void begin() {
        org.apache.log4j.Logger.getRootLogger().removeAllAppenders();
        org.apache.log4j.BasicConfigurator.configure();
        final CampaignClockAPI clock = fake(CampaignClockAPI.class, "getTimestamp", (Fn) a -> (long) (day * 1000), "getElapsedDaysSince", (Fn) a -> day - ((Long) a[0]) / 1000f);
        MemoryAPI memory = fake(MemoryAPI.class, "contains", (Fn) a -> MEMORY.containsKey(a[0]), "get", (Fn) a -> MEMORY.get(a[0]),
                "getBoolean", (Fn) a -> Boolean.TRUE.equals(MEMORY.get(a[0])), "getString", (Fn) a -> (String) MEMORY.get(a[0]),
                "getInt", (Fn) a -> MEMORY.get(a[0]) == null ? 0 : ((Number) MEMORY.get(a[0])).intValue(),
                "set", (Fn) a -> MEMORY.put((String) a[0], a[1]));
        CargoAPI cargo = fake(CargoAPI.class, "getCommodityQuantity", (Fn) a -> CARGO.containsKey(a[0]) ? CARGO.get(a[0]) : 0f,
                "addCommodity", (Fn) a -> CARGO.put((String) a[0], (CARGO.containsKey(a[0]) ? CARGO.get(a[0]) : 0f) + (Float) a[1]));
        FleetDataAPI data = fake(FleetDataAPI.class, "getMembersListCopy", (Fn) a -> new ArrayList<Object>(MEMBERS),
                "addFleetMember", (Fn) a -> {
                    MEMBERS.add(a[0]);
                    return null;
                }, "removeFleetMember", (Fn) a -> {
                    MEMBERS.remove(a[0]);
                    return null;
                });
        CampaignFleetAPI player = fake(CampaignFleetAPI.class, "getFleetData", data, "getCargo", cargo);
        Global.setFactory(FACTORY);
        Global.setSector(fake(SectorAPI.class, "getClock", clock, "getMemoryWithoutUpdate", memory, "getStarSystems", SYSTEMS, "getAllLocations", SYSTEMS,
                "getEconomy", fake(EconomyAPI.class), "getFaction", (Fn) a -> FACTIONS.get(a[0]), "getCampaignUI", fake(CampaignUIAPI.class, "cmdSave", true),
                "getPlayerFleet", (Fn) a -> SHOW_FLEET ? player : null, "addTransientScript", (Fn) a -> {
                    SCRIPTS.add((EveryFrameScript) a[0]);
                    return null;
                }));
        Global.setSettings(fake(SettingsAPI.class, "fileExistsInCommon", (Fn) a -> COMMON.containsKey(a[0]), "readTextFileFromCommon", (Fn) a -> COMMON.get(a[0]),
                "writeTextFileToCommon", (Fn) a -> COMMON.put((String) a[0], (String) a[1]), "getAllHullModSpecs", HULLMODS,
                "getHullModSpec", (Fn) a -> fake(HullModSpecAPI.class), "getVariant", (Fn) a -> variant()));
    }

    static boolean SHOW_FLEET = true;

    static ShipVariantAPI variant() {
        return fake(ShipVariantAPI.class, "clone", (Fn) a -> variant(), "getHullSpec", fake(ShipHullSpecAPI.class));
    }

    static void config(String json) {
        COMMON.put(ProbeFiles.CONFIG, json.replace('\'', '"'));
    }

    static void say(String text) {
        System.out.println("SAY " + text);
    }

    public static void main(String[] args) throws Exception {
        begin();
        ProbeWorld.class.getDeclaredMethod(args[0]).invoke(null);
    }

    // ---- scenarios -------------------------------------------------------------------------------------------------

    static List<Object> home() {
        return new ArrayList<Object>(Arrays.asList((Object) entity(JumpPointAPI.class, "jump"), entity(CustomCampaignEntityAPI.class, "relay"),
                entity(CustomCampaignEntityAPI.class, "wreck"), entity(CustomCampaignEntityAPI.class, "junk1", "orbital_junk"),
                entity(AsteroidAPI.class, "rock1"), entity(AsteroidAPI.class, "rock2")));
    }

    static void reload() {
        SHOW_FLEET = false;
        config("{'save_reload':{'after_days':2},'mod_systems':['Beta Star System'],'factions':[]}");
        List<Object> alpha = home();
        List<Object> beta = new ArrayList<Object>(Arrays.asList((Object) entity(CustomCampaignEntityAPI.class, "gate")));
        SYSTEMS.add(system("Alpha", alpha));
        SYSTEMS.add(system("Beta", beta));
        SaveReloadStage.onGameLoad();
        day = 2f;
        SCRIPTS.get(0).advance(0f);
        // The game's own change around a save: other asteroids and junk, fewer of them.
        alpha.subList(3, 6).clear();
        alpha.add(entity(AsteroidAPI.class, "rock9"));
        say("healthy");
        SaveReloadStage.onGameLoad();
        alpha.remove(2);
        beta.clear();
        say("lost");
        SaveReloadStage.onGameLoad();
        COMMON.put(SaveReloadStage.FILE, COMMON.get(SaveReloadStage.FILE).replace("\"v\":2", "\"v\":1"));
        say("old");
        SaveReloadStage.onGameLoad();
    }

    static FleetMemberAPI ship(final int statuses) {
        FleetMemberStatusAPI status = fake(FleetMemberStatusAPI.class, "getNumStatuses", statuses, "setHullFraction", (Fn) a -> {
            say("set module " + a[0]);
            return null;
        });
        return fake(FleetMemberAPI.class, "getHullId", "hull", "getStatus", status);
    }

    static void scenario() {
        MEMBERS.add(ship(3));
        config("{'scenario_steps':[{'step':'damage_player_module','module_index':1,'hull_fraction':0.5},"
                + "{'step':'damage_player_module','module_index':9,'hull_fraction':0.5},{'step':'advance_days','days':2},"
                + "{'step':'destroy_player_module','module_index':2}]}");
        new ScenarioRunner().advance(0f); // and the game is saved during the wait
        say("reloaded");
        ScenarioRunner again = new ScenarioRunner();
        again.advance(0f);
        day = 2f;
        again.advance(0f);
        say("old-save");
        MEMORY.clear();
        MEMORY.put("$bf_probe_scenario_ran", true);
        ScenarioRunner old = new ScenarioRunner();
        old.advance(0f);
        day = 4f;
        old.advance(0f);
    }

    static void done() {
        config("{'variants':{'a':'a1','b':'b1','c':'c1'},'combat_cap_per_side':1}"); // two rounds
        COMMON.put(ProbeRun.FILE, "{\"manifest_id\":\"M\\rX\"}");
        ProbeDone.campaignEnded();
        COMMON.remove(ProbeFiles.CONFIG);
        ProbeDone.combatEnded();
        say("first round, marker " + COMMON.containsKey(ProbeDone.FILE));
        ProbeDone.combatEnded();
        say("second round, marker " + COMMON.containsKey(ProbeDone.FILE));
    }

    static void doneUnknown() {
        ProbeDone.campaignEnded();
        ProbeDone.combatEnded();
        say("marker " + COMMON.containsKey(ProbeDone.FILE));
    }

    static HullModSpecAPI hullMod(String id, String mod, final boolean broken) {
        HullModEffect effect = fake(HullModEffect.class, "getDescriptionParam", (Fn) a -> {
            if (broken && a.length == 3) {
                throw new NoSuchMethodError("gone");
            }
            return "x";
        });
        return fake(HullModSpecAPI.class, "getId", id, "getEffect", effect, "getSourceMod", fake(ModSpecAPI.class, "getId", mod));
    }

    static void tally() throws Exception {
        config("{'target_mod_id':'group:m1','factions':['gone','mute'],'patched_factions':['elsewhere'],'class_sweep':['no.Such','java.lang.String'],"
                + "'group_members':{'m1':{'factions':['gone','mute','elsewhere'],'classes':['no.Such','java.lang.String']}}}");
        FACTIONS.put("mute", fake(FactionAPI.class));
        HULLMODS.add(hullMod("good", "m1", false));
        HULLMODS.add(hullMod("bad", "m1", true));
        HULLMODS.add(hullMod("other", "vanilla", true));
        ProbeConfig config = ProbeConfig.load();
        CampaignProbeScript script = new CampaignProbeScript();
        Field held = CampaignProbeScript.class.getDeclaredField("config");
        held.setAccessible(true);
        held.set(script, config);
        Method fleets = CampaignProbeScript.class.getDeclaredMethod("checkFactionFleetGeneration");
        fleets.setAccessible(true);
        fleets.invoke(script);
        HullModDescriptionProbe.run();
        ProbeExercised.answered("classes", "java.lang.String");
        for (String stage : new String[] {"faction-fleet-gen", "hullmod-descriptions", "class-sweep"}) {
            ProbeExercised.afterCheck(stage, config);
        }
        ProbeExercised.emitAll();
    }

    static void perf() throws Exception {
        CampaignPerfScript script = new CampaignPerfScript();
        script.advance(0f);
        Field last = CampaignPerfScript.class.getDeclaredField("lastNanos");
        last.setAccessible(true);
        last.setLong(script, System.nanoTime() - 5000000000L);
        day = 1f;
        script.advance(0f);
        day = 2f;
        script.advance(0f);
    }

    static void gene() throws Exception {
        config("{'gene_checks':[{'ref':'hullmod:probe_mod','cargo':['food']}]}");
        for (int load = 1; load <= 2; load++) {
            GeneExpressionProbe probe = new GeneExpressionProbe();
            probe.arm();
            probe.advance(1f);
            say("load " + load + " ships " + MEMBERS.size() + " food " + CARGO.get("food"));
            CARGO.put("food", 40f);
        }
    }

    static void lines() {
        ProbeLog.emit("x", "INFO", "a\nb\rc", "d\r\ne\rf|g\u2028h");
    }
}
