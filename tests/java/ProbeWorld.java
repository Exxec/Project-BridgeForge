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
import com.fs.starfarer.api.ui.CustomPanelAPI;
import com.fs.starfarer.api.ui.TooltipMakerAPI;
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
    static final List<Object> MARKETS = new ArrayList<Object>();
    static final List<Object> HULLS = new ArrayList<Object>();
    static final Set<String> GONE = new HashSet<String>(); // class names, variants and shops that no longer work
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
                "getEconomy", fake(EconomyAPI.class, "getMarketsCopy", MARKETS), "getFaction", (Fn) a -> FACTIONS.get(a[0]), "getCampaignUI", fake(CampaignUIAPI.class, "cmdSave", true),
                "getPlayerFleet", (Fn) a -> SHOW_FLEET ? player : null, "addTransientScript", (Fn) a -> {
                    SCRIPTS.add((EveryFrameScript) a[0]);
                    return null;
                }));
        Global.setSettings(fake(SettingsAPI.class, "fileExistsInCommon", (Fn) a -> COMMON.containsKey(a[0]), "readTextFileFromCommon", (Fn) a -> COMMON.get(a[0]),
                "writeTextFileToCommon", (Fn) a -> COMMON.put((String) a[0], (String) a[1]), "getAllHullModSpecs", HULLMODS,
                "createCustom", fake(CustomPanelAPI.class, "createUIElement", fake(TooltipMakerAPI.class)),
                "getHullModSpec", (Fn) a -> fake(HullModSpecAPI.class), "getVariant", (Fn) a -> variant(),
                "doesVariantExist", (Fn) a -> !GONE.contains(a[0]), "getAllShipHullSpecs", HULLS, "getHullSpec", (Fn) a -> hull((String) a[0]),
                "getFighterWingSpec", (Fn) a -> GONE.contains(a[0]) ? null : fake(com.fs.starfarer.api.loading.FighterWingSpecAPI.class),
                "getModManager", fake(com.fs.starfarer.api.ModManagerAPI.class), "getScriptClassLoader", new ClassLoader(ProbeWorld.class.getClassLoader()) {
                    @Override
                    public Class<?> loadClass(String name) throws ClassNotFoundException {
                        if (GONE.contains(name)) {
                            throw new NoClassDefFoundError(name);
                        }
                        return super.loadClass(name);
                    }
                }));
    }

    static boolean SHOW_FLEET = true;

    static Object hull(String id) {
        for (Object hull : HULLS) {
            if (((ShipHullSpecAPI) hull).getHullId().equals(id)) {
                return hull;
            }
        }
        return null;
    }

    static ShipVariantAPI variant() {
        return fake(ShipVariantAPI.class, "clone", (Fn) a -> variant(), "getHullSpec", fake(ShipHullSpecAPI.class, "getHullId", "some_hull"));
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
                entity(AsteroidAPI.class, "rock1"), entity(AsteroidAPI.class, "rock2"),
                fake(CustomCampaignEntityAPI.class, "getId", "fading", "isExpired", true)));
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
        alpha.subList(3, 7).clear();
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

    /** A hull mod of m1 whose `section` uses the ship it is given without looking. */
    static HullModSpecAPI codexMod(String id, String section, Object... spec) {
        HullModEffect effect = fake(HullModEffect.class, "hasSModEffectSection", true, section, (Fn) a -> ((com.fs.starfarer.api.combat.ShipAPI) a[2]).getId());
        List<Object> all = new ArrayList<Object>(Arrays.asList("getId", id, "getEffect", effect, "getSourceMod", fake(ModSpecAPI.class, "getId", "m1")));
        all.addAll(Arrays.asList(spec));
        return fake(HullModSpecAPI.class, all.toArray());
    }

    static void tally() throws Exception {
        tally("");
    }

    static void tallyOfTwo() throws Exception {
        tally(",'m2':{}");
    }

    static Object call(CampaignProbeScript script, String check) throws Exception {
        Method method = CampaignProbeScript.class.getDeclaredMethod(check);
        method.setAccessible(true);
        return method.invoke(script);
    }

    static CampaignProbeScript script(ProbeConfig config) throws Exception {
        CampaignProbeScript script = new CampaignProbeScript();
        Field held = CampaignProbeScript.class.getDeclaredField("config");
        held.setAccessible(true);
        held.set(script, config);
        return script;
    }

    static void tally(String second) throws Exception {
        config("{'target_mod_id':'group:m1','factions':['gone','mute','hegemony'],'patched_factions':['elsewhere'],"
                + "'group_members':{'m1':{'factions':['gone','mute','elsewhere','hegemony']}" + second + "}}");
        FACTIONS.put("mute", fake(FactionAPI.class));
        HULLMODS.add(hullMod("good", "m1", false));
        HULLMODS.add(fake(HullModSpecAPI.class, "getId", "percent", "getEffect", fake(HullModEffect.class), "getSourceMod", fake(ModSpecAPI.class, "getId", "m1"),
                "getDescription", (Fn) a -> String.format("50% more")));
        HULLMODS.add(hullMod("bad", "m1", true));
        HULLMODS.add(hullMod("other", "vanilla", true));
        HULLMODS.add(codexMod("page", "addPostDescriptionSection"));
        HULLMODS.add(codexMod("smod", "addSModSection"));
        HULLMODS.add(codexMod("hidden", "addPostDescriptionSection", "isHiddenEverywhere", true));
        HULLMODS.add(codexMod("untold", "addPostDescriptionSection", "hasTag", (Fn) a -> "hide_in_codex".equals(a[0])));
        ProbeConfig config = ProbeConfig.load();
        call(script(config), "checkFactionFleetGeneration");
        HullModDescriptionProbe.run();
        for (String stage : new String[] {"faction-fleet-gen", "hullmod-descriptions"}) {
            ProbeExercised.afterCheck(stage, config);
        }
        ProbeExercised.emitAll();
    }

    /** The probe's own stages over a mod whose things all work, and again when some of them have stopped working. */
    static void stages() throws Exception {
        final Object plugin = fake(SubmarketPlugin.class, "updateCargoPrePlayerInteraction", (Fn) a -> {
            if (GONE.contains("shop")) {
                throw new IllegalStateException("no stock");
            }
            return null;
        });
        Object shop = fake(com.fs.starfarer.api.campaign.econ.SubmarketAPI.class, "getSpecId", "shop", "getPlugin", plugin);
        MARKETS.add(fake(com.fs.starfarer.api.campaign.econ.MarketAPI.class, "getId", "town", "getFactionId", "fine", "getSubmarketsCopy", Arrays.asList(shop)));
        HULLS.add(fake(ShipHullSpecAPI.class, "getHullId", "ours", "getSourceMod", fake(ModSpecAPI.class, "getId", "m1")));
        HULLS.add(fake(ShipHullSpecAPI.class, "getHullId", "theirs"));
        FACTIONS.put("fine", fake(FactionAPI.class, "getId", "fine", "getKnownShips", new HashSet<Object>(Arrays.asList("theirs"))));
        config("{'target_mod_id':'group:m1,m2','factions':['fine'],'class_sweep':['java.lang.String','java.lang.Integer'],'content_wings':['w1','w2'],"
                + "'content_variants':{'ship':[],'other':['v1','v2','v3']},'mission_fleets':{'ship':['v1'],'wing':[]},'expect_supply':['grain'],"
                + "'group_members':{'m1':{'factions':['fine'],'variants':['v1','v2','v3'],'wings':['w1','w2'],'missions':['v1'],"
                + "'classes':['java.lang.String','java.lang.Integer']},'m2':{}}}");
        ProbeConfig config = ProbeConfig.load();
        everyStage(config);
        call(script(config), "checkFactionKnownLists");
        call(script(config), "checkMarketSupply");
        say("later");
        GONE.addAll(Arrays.asList("java.lang.String", "v2", "w1", "w2", "shop"));
        FLEET_SHIPS = 0;
        everyStage(config);
    }

    static int FLEET_SHIPS = 2; // what the test's FleetFactoryV3 puts in a fleet

    static void everyStage(ProbeConfig config) throws Exception {
        String[][] checks = {{"checkClassSweep", "class-sweep"}, {"checkContentIds", "content-ids"}, {"checkMissionFleets", "mission-fleets"},
                {"checkFactionFleetGeneration", "faction-fleet-gen"}, {"checkSubmarketStock", "submarket-stock"}};
        CampaignProbeScript script = script(config);
        for (String[] check : checks) {
            call(script, check[0]);
            ProbeExercised.afterCheck(check[1], config);
        }
        ProbeExercised.emitAll();
    }

    static void parity() throws Exception {
        config("{'content_parity':{'m1':{'frobs':['a']}}}");
        ContentParityProbe.run();
    }

    /** A systems text too long to be stored whole: every character of these ids takes six in the file. */
    static void cut() {
        SHOW_FLEET = false;
        config("{'save_reload':{'after_days':2},'factions':[]}");
        List<Object> last = new ArrayList<Object>();
        for (String name : new String[] {"A", "B", "C", "D"}) {
            List<Object> entities = "D".equals(name) ? last : new ArrayList<Object>();
            for (int i = 0; i < 250; i++) {
                entities.add(entity(CustomCampaignEntityAPI.class, i + new String(new char[400]).replace('\0', '\u2010')));
            }
            SYSTEMS.add(system(name, entities));
        }
        SaveReloadStage.onGameLoad();
        day = 2f;
        SCRIPTS.get(0).advance(0f);
        say("stored " + COMMON.get(SaveReloadStage.FILE).length());
        last.remove(0);
        SaveReloadStage.onGameLoad();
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
