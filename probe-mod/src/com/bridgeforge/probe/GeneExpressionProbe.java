package com.bridgeforge.probe;

import com.fs.starfarer.api.campaign.rules.MemoryAPI;
import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.campaign.CampaignFleetAPI;
import com.fs.starfarer.api.campaign.CargoAPI;
import com.fs.starfarer.api.campaign.FactionAPI;
import com.fs.starfarer.api.campaign.StarSystemAPI;
import com.fs.starfarer.api.campaign.econ.Industry;
import com.fs.starfarer.api.campaign.econ.MarketAPI;
import com.fs.starfarer.api.combat.ShipVariantAPI;
import com.fs.starfarer.api.fleet.FleetMemberAPI;
import com.fs.starfarer.api.fleet.FleetMemberType;
import com.fs.starfarer.api.impl.campaign.fleets.FleetFactoryV3;
import com.fs.starfarer.api.impl.campaign.fleets.FleetParamsV3;
import com.fs.starfarer.api.impl.campaign.ids.FleetTypes;
import com.fs.starfarer.api.impl.campaign.ids.Stats;
import com.fs.starfarer.api.loading.VariantSource;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * The campaign half of a gene's expression checks (94.G6; see {@link GeneChecks}).
 * <ul>
 *   <li>{@code star-system}: exactly one system of that name is in the sector, and it has planets;</li>
 *   <li>{@code industry}: a market has it, working, and taking its effect off and putting it back
 *   ({@code Industry.unapply()/apply()}) changes and then restores the market's numbers;</li>
 *   <li>{@code hullmod} with {@code cargo}: the player's fleet gets {@link #CARGO_AMOUNT} of each commodity the gene names and
 *   carries it for a control day without the hull mod, then a day with one ship that has it. OK when an amount held still on the
 *   control day and changed on the second, and no other hull mod under test watches that commodity. Because of this the
 *   campaign checks of such a run start a day later ({@link #extraDays()}).</li>
 *   <li>{@code hullmod} with {@code variant} as well (0.3.9, 94.G7): that variant's hull has the hull mod built in, so the ship is
 *   added as it is and nothing is fitted;</li>
 *   <li>{@code fields:<faction>} with {@code hulls}, {@code weapons} and {@code wings} (0.3.9): the faction knows them all, and
 *   each hull is in at least one of {@link #FLEETS} patrols the game builds for it.</li>
 * </ul>
 * API: javap of RC10's starfarer.api.jar, 2026-12-23.
 */
final class GeneExpressionProbe {

    private static final String CARRIER_VARIANT = "wolf_CS";  // in the filler fleet too (MissionDefinition)
    private static final String SHIPS_KEY = "$bf_probe_gene_ships";  // the ids of the test ships in this save
    private static final float CARGO_AMOUNT = 100f;
    private static final float CHANGED = 0.01f;
    private static final int FLEETS = 40;
    private static final float FLEET_POINTS = 120f;

    private static final class Fitted {
        final JSONObject check;
        final FleetMemberAPI member;
        final Map<String, Float> before = new LinkedHashMap<String, Float>();
        final Map<String, Float> controlled = new LinkedHashMap<String, Float>();

        Fitted(JSONObject check, FleetMemberAPI member) {
            this.check = check;
            this.member = member;
        }
    }

    private final List<JSONObject> waiting = new ArrayList<JSONObject>();
    private final List<Fitted> fitted = new ArrayList<Fitted>();
    private final Map<String, Float> gifts = new LinkedHashMap<String, Float>();
    private final Map<String, Integer> watchers = new LinkedHashMap<String, Integer>();

    /** At the first campaign tick: load the cargo, for a control day without any hull mod under test. */
    void arm() throws Exception {
        waiting.addAll(GeneChecks.ofKind("hullmod"));
        for (JSONObject check : waiting) {
            for (String id : GeneChecks.strings(check, "cargo")) {
                Integer count = watchers.get(id);
                watchers.put(id, count == null ? 1 : count + 1);
            }
        }
        if (watchers.isEmpty()) {
            return;
        }
        // 0.3.20: the save holds what an earlier load of it was given, and each load added the cargo and a ship again.
        MemoryAPI memory = Global.getSector().getMemoryWithoutUpdate();
        boolean before = memory.contains(SHIPS_KEY);
        removeEarlierShips(memory.getString(SHIPS_KEY));
        memory.set(SHIPS_KEY, "");
        CargoAPI cargo = Global.getSector().getPlayerFleet().getCargo();
        for (String id : watchers.keySet()) {
            float add = before ? Math.max(0f, CARGO_AMOUNT - cargo.getCommodityQuantity(id)) : CARGO_AMOUNT;
            if (add > 0f) {
                cargo.addCommodity(id, add);
            }
            gifts.put(id, cargo.getCommodityQuantity(id));
        }
    }

    private static void removeEarlierShips(String ids) {
        if (ids == null || ids.length() == 0) {
            return;
        }
        List<String> old = Arrays.asList(ids.split(","));
        CampaignFleetAPI fleet = Global.getSector().getPlayerFleet();
        for (FleetMemberAPI member : fleet.getFleetData().getMembersListCopy()) {
            if (old.contains(member.getId())) {
                fleet.getFleetData().removeFleetMember(member);
            }
        }
    }

    /** How much later than usual the campaign checks start: a day for the hull mods, after their control day. */
    float extraDays() {
        return waiting.isEmpty() && fitted.isEmpty() ? 0f : 1f;
    }

    /** Each tick before the checks: when the control day is over, fit the hull mods. */
    void advance(float days) {
        if (waiting.isEmpty() || days < 1f) {
            return;
        }
        for (JSONObject check : waiting) {
            try {
                fit(check);
            } catch (Throwable t) {
                GeneChecks.problem(check, "fitting it", t);
            }
        }
        waiting.clear();
    }

    private void fit(JSONObject check) {
        String id = GeneChecks.id(check);
        if (Global.getSettings().getHullModSpec(id) == null) {
            GeneChecks.emit(ProbeLog.STATUS_FAIL, check, "the game has no such hull mod");
            return;
        }
        CampaignFleetAPI fleet = Global.getSector().getPlayerFleet();
        String own = check.optString("variant");
        ShipVariantAPI variant = Global.getSettings().getVariant(own.length() == 0 ? CARRIER_VARIANT : own).clone();
        if (own.length() > 0 && !variant.getHullSpec().isBuiltInMod(id)) {
            GeneChecks.emit(ProbeLog.STATUS_FAIL, check, own + " does not have it built in");
            return;
        }
        // As a player's refit does. The game saves a STOCK variant by its id alone, so the hull mod was lost with the save
        // (P1CYCC-RC10-20261223: the saved game named it nowhere).
        variant.setSource(VariantSource.REFIT);
        if (own.length() == 0) {
            variant.addMod(id);
        }
        FleetMemberAPI member = Global.getFactory().createFleetMember(FleetMemberType.SHIP, variant);
        fleet.getFleetData().addFleetMember(member);
        MemoryAPI memory = Global.getSector().getMemoryWithoutUpdate();
        String ids = memory.getString(SHIPS_KEY);
        memory.set(SHIPS_KEY, (ids == null || ids.length() == 0 ? "" : ids + ",") + member.getId());
        Fitted one = new Fitted(check, member);
        for (String commodity : GeneChecks.strings(check, "cargo")) {
            one.controlled.put(commodity, gifts.get(commodity));
            one.before.put(commodity, fleet.getCargo().getCommodityQuantity(commodity));
        }
        fitted.add(one);
    }

    void run() throws Exception {
        for (JSONObject check : GeneChecks.ofKind("star-system")) {
            try {
                starSystem(check);
            } catch (Throwable t) {
                GeneChecks.problem(check, "in the sector", t);
            }
        }
        for (JSONObject check : GeneChecks.ofKind("industry")) {
            try {
                industry(check);
            } catch (Throwable t) {
                GeneChecks.problem(check, "at its market", t);
            }
        }
        for (JSONObject check : GeneChecks.ofKind("fields")) {
            try {
                fields(check);
            } catch (Throwable t) {
                GeneChecks.problem(check, "building its fleets", t);
            }
        }
        for (Fitted one : fitted) {
            hullMod(one);
        }
        fitted.clear();
    }

    private static void starSystem(JSONObject check) {
        String id = GeneChecks.id(check);
        StringBuilder seen = new StringBuilder();
        int count = 0;
        int planets = 0;
        for (StarSystemAPI system : Global.getSector().getStarSystems()) {
            if (!id.equals(system.getBaseName()) && !id.equals(system.getId())) {
                continue;
            }
            count++;
            int markets = Global.getSector().getEconomy().getMarkets(system).size();
            planets += system.getPlanets().size();
            seen.append("; planets=").append(system.getPlanets().size()).append(" markets=").append(markets)
                    .append(" entities=").append(system.getAllEntities().size());
        }
        String status = count != 1 ? ProbeLog.STATUS_FAIL : planets == 0 ? ProbeLog.STATUS_INFO : ProbeLog.STATUS_OK;
        GeneChecks.emit(status, check, "systems of that name=" + count + seen);
    }

    private static void fields(JSONObject check) {
        String id = GeneChecks.id(check);
        FactionAPI faction = Global.getSector().getFaction(id);
        List<String> unknown = new ArrayList<String>();
        List<String> hulls = GeneChecks.strings(check, "hulls");
        for (String hull : hulls) {
            if (!faction.getKnownShips().contains(hull)) {
                unknown.add(hull);
            }
        }
        for (String weapon : GeneChecks.strings(check, "weapons")) {
            if (!faction.getKnownWeapons().contains(weapon)) {
                unknown.add(weapon);
            }
        }
        for (String wing : GeneChecks.strings(check, "wings")) {
            if (!faction.getKnownFighters().contains(wing)) {
                unknown.add(wing);
            }
        }
        Map<String, Integer> found = new LinkedHashMap<String, Integer>();
        for (String hull : hulls) {
            found.put(hull, 0);
        }
        int ships = 0;
        for (int i = 0; i < FLEETS; i++) {
            FleetParamsV3 params = new FleetParamsV3();
            params.factionId = id;
            params.fleetType = FleetTypes.PATROL_MEDIUM;
            params.combatPts = FLEET_POINTS;
            params.ignoreMarketFleetSizeMult = Boolean.TRUE;
            params.random = new java.util.Random(1000L + i);
            CampaignFleetAPI fleet = FleetFactoryV3.createFleet(params);
            if (fleet == null) {
                continue;
            }
            for (FleetMemberAPI member : fleet.getFleetData().getMembersListCopy()) {
                ships++;
                String hull = member.getHullSpec().getBaseHullId();
                if (found.containsKey(hull)) {
                    found.put(hull, found.get(hull) + 1);
                }
            }
        }
        boolean all = !found.containsValue(0);
        String status = !unknown.isEmpty() ? ProbeLog.STATUS_FAIL : all ? ProbeLog.STATUS_OK : ProbeLog.STATUS_INFO;
        GeneChecks.emit(status, check, "in " + FLEETS + " patrols of " + ships + " ships: " + found
                + (unknown.isEmpty() ? "" : "; the faction does not know " + unknown));
    }

    private static void industry(JSONObject check) {
        String id = GeneChecks.id(check);
        int markets = 0;
        String idle = "";
        for (MarketAPI market : Global.getSector().getEconomy().getMarketsCopy()) {
            Industry industry = market.getIndustry(id);
            if (industry == null) {
                continue;
            }
            markets++;
            if (!industry.isFunctional()) {
                idle = " (not working at " + market.getId() + ")";
                continue;
            }
            Map<String, Float> on = numbers(market);
            industry.unapply();
            Map<String, Float> off;
            try {
                off = numbers(market);
            } finally {
                industry.apply();
            }
            String effect = changes(off, on);
            String left = changes(on, numbers(market));
            if (effect.length() > 0) {
                // An installed item is taken off with the industry, so its effect cannot be told from the industry's own.
                boolean item = industry.getSpecialItem() != null;
                GeneChecks.emit(left.length() == 0 && !item ? ProbeLog.STATUS_OK : ProbeLog.STATUS_INFO, check,
                        "at " + market.getId() + (item ? " (with an item installed)" : "") + ", without it -> with it:" + effect
                        + (left.length() == 0 ? "" : "; NOT the same after putting it back:" + left));
                return;
            }
        }
        if (markets == 0) {
            GeneChecks.emit(ProbeLog.STATUS_FAIL, check, "no market has it");
        } else {
            GeneChecks.emit(ProbeLog.STATUS_INFO, check, "on " + markets + " market(s)" + idle + "; none of the watched numbers depends on it");
        }
    }

    private static Map<String, Float> numbers(MarketAPI market) {
        Map<String, Float> values = new LinkedHashMap<String, Float>();
        values.put("stability", market.getStabilityValue());
        values.put("hazard", market.getHazardValue());
        values.put("accessibility", market.getAccessibilityMod().computeEffective(0f));
        values.put("upkeep", market.getIndustryUpkeep());
        for (String stat : new String[] {Stats.GROUND_DEFENSES_MOD, Stats.COMBAT_FLEET_SIZE_MULT, Stats.FLEET_QUALITY_MOD,
                Stats.PATROL_NUM_LIGHT_MOD, Stats.PATROL_NUM_MEDIUM_MOD, Stats.PATROL_NUM_HEAVY_MOD, Stats.OFFICER_PROB_MOD}) {
            values.put(stat, market.getStats().getDynamic().getMod(stat).computeEffective(1f));
        }
        return values;
    }

    private static String changes(Map<String, Float> from, Map<String, Float> to) {
        StringBuilder text = new StringBuilder();
        for (Map.Entry<String, Float> entry : from.entrySet()) {
            float now = to.get(entry.getKey());
            if (Math.abs(now - entry.getValue()) > CHANGED) {
                text.append(' ').append(entry.getKey()).append('=').append(entry.getValue()).append("->").append(now);
            }
        }
        return text.toString();
    }

    /** The ship's other hull mods: the day with the ship is a day with them too, so the reader must see them. */
    private static String others(FleetMemberAPI member, String id) {
        List<String> names = new ArrayList<String>(member.getVariant().getHullMods());
        names.remove(id);
        return names.isEmpty() ? "" : " (with it on the ship: " + names + ")";
    }

    private void hullMod(Fitted one) {
        try {
            String id = GeneChecks.id(one.check);
            CampaignFleetAPI fleet = Global.getSector().getPlayerFleet();
            boolean kept = fleet.getFleetData().getMembersListCopy().contains(one.member) && one.member.getVariant().hasHullMod(id);
            if (!kept) {
                GeneChecks.emit(ProbeLog.STATUS_FAIL, one.check, "the ship or its hull mod is no longer in the player's fleet");
                return;
            }
            StringBuilder amounts = new StringBuilder();
            boolean changed = false;
            for (Map.Entry<String, Float> entry : one.before.entrySet()) {
                float now = fleet.getCargo().getCommodityQuantity(entry.getKey());
                float gift = one.controlled.get(entry.getKey());
                boolean still = Math.abs(entry.getValue() - gift) <= CHANGED;
                boolean alone = watchers.get(entry.getKey()) == 1;
                changed |= still && alone && Math.abs(now - entry.getValue()) > CHANGED;
                amounts.append(' ').append(entry.getKey()).append('=').append(gift).append("->").append(entry.getValue())
                        .append("->").append(now).append(alone ? "" : " (another hull mod under test watches it too)");
            }
            GeneChecks.emit(changed ? ProbeLog.STATUS_OK : ProbeLog.STATUS_INFO, one.check, "on a " + one.member.getVariant().getHullVariantId() + others(one.member, id)
                    + (one.before.isEmpty() ? "; its gene names no cargo to watch"
                    : "; cargo at the start, after a day without it, after a day with it:" + amounts));
        } catch (Throwable t) {
            GeneChecks.problem(one.check, "a day later", t);
        }
    }
}
