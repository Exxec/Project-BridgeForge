package com.bridgeforge.probe;

import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.campaign.CampaignFleetAPI;
import com.fs.starfarer.api.campaign.CargoAPI;
import com.fs.starfarer.api.campaign.StarSystemAPI;
import com.fs.starfarer.api.campaign.econ.Industry;
import com.fs.starfarer.api.campaign.econ.MarketAPI;
import com.fs.starfarer.api.combat.ShipVariantAPI;
import com.fs.starfarer.api.fleet.FleetMemberAPI;
import com.fs.starfarer.api.fleet.FleetMemberType;
import com.fs.starfarer.api.impl.campaign.ids.Stats;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * The campaign half of a gene's expression checks (94.G6; see {@link GeneChecks}).
 * <ul>
 *   <li>{@code star-system}: exactly one system of that name is in the sector;</li>
 *   <li>{@code industry}: a market has it, working, and taking its effect off and putting it back
 *   ({@code Industry.unapply()/apply()}) changes and then restores the market's numbers;</li>
 *   <li>{@code hullmod} with {@code cargo}: a ship carrying it joins the player's fleet at the first tick with
 *   {@link #CARGO_AMOUNT} of each commodity its gene names; a day later one of those amounts has changed. Nothing else in the
 *   game uses up such cargo, but fuel, supplies and crew are used by any fleet, so those three are never counted.</li>
 * </ul>
 * API: javap of RC10's starfarer.api.jar, 2026-12-23.
 */
final class GeneExpressionProbe {

    private static final String CARRIER_VARIANT = "wolf_CS";  // in the filler fleet too (MissionDefinition)
    private static final float CARGO_AMOUNT = 100f;
    private static final float CHANGED = 0.01f;

    private static final class Fitted {
        final JSONObject check;
        final FleetMemberAPI member;
        final Map<String, Float> before = new LinkedHashMap<String, Float>();

        Fitted(JSONObject check, FleetMemberAPI member) {
            this.check = check;
            this.member = member;
        }
    }

    private final List<Fitted> fitted = new ArrayList<Fitted>();

    /** At the first campaign tick, so a day passes before {@link #run()} looks. */
    void arm() throws Exception {
        for (JSONObject check : GeneChecks.ofKind("hullmod")) {
            try {
                fit(check);
            } catch (Throwable t) {
                GeneChecks.problem(check, "fitting it", t);
            }
        }
        // Read the starting amounts after every gift, so two genes that use one commodity do not count each other's gift.
        CargoAPI cargo = Global.getSector().getPlayerFleet().getCargo();
        for (Fitted one : fitted) {
            for (String id : GeneChecks.strings(one.check, "cargo")) {
                one.before.put(id, cargo.getCommodityQuantity(id));
            }
        }
    }

    private void fit(JSONObject check) {
        String id = GeneChecks.id(check);
        if (Global.getSettings().getHullModSpec(id) == null) {
            GeneChecks.emit(ProbeLog.STATUS_FAIL, check, "the game has no such hull mod");
            return;
        }
        CampaignFleetAPI fleet = Global.getSector().getPlayerFleet();
        ShipVariantAPI variant = Global.getSettings().getVariant(CARRIER_VARIANT).clone();
        variant.addMod(id);
        FleetMemberAPI member = Global.getFactory().createFleetMember(FleetMemberType.SHIP, variant);
        fleet.getFleetData().addFleetMember(member);
        for (String commodity : GeneChecks.strings(check, "cargo")) {
            fleet.getCargo().addCommodity(commodity, CARGO_AMOUNT);
        }
        fitted.add(new Fitted(check, member));
    }

    void run() throws Exception {
        for (JSONObject check : GeneChecks.ofKind("star-system")) {
            starSystem(check);
        }
        for (JSONObject check : GeneChecks.ofKind("industry")) {
            try {
                industry(check);
            } catch (Throwable t) {
                GeneChecks.problem(check, "at its market", t);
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
        for (StarSystemAPI system : Global.getSector().getStarSystems()) {
            if (!id.equals(system.getBaseName()) && !id.equals(system.getId())) {
                continue;
            }
            count++;
            int markets = Global.getSector().getEconomy().getMarkets(system).size();
            seen.append("; planets=").append(system.getPlanets().size()).append(" markets=").append(markets)
                    .append(" entities=").append(system.getAllEntities().size());
        }
        GeneChecks.emit(count == 1 ? ProbeLog.STATUS_OK : ProbeLog.STATUS_FAIL, check, "systems of that name=" + count + seen);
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
                GeneChecks.emit(ProbeLog.STATUS_OK, check, "at " + market.getId() + ", without it -> with it:" + effect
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

    private static void hullMod(Fitted one) {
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
                changed |= Math.abs(now - entry.getValue()) > CHANGED;
                amounts.append(' ').append(entry.getKey()).append('=').append(entry.getValue()).append("->").append(now);
            }
            GeneChecks.emit(changed ? ProbeLog.STATUS_OK : ProbeLog.STATUS_INFO, one.check, "carried a day by a " + CARRIER_VARIANT
                    + (one.before.isEmpty() ? "; its gene names no cargo to watch" : "; cargo:" + amounts));
        } catch (Throwable t) {
            GeneChecks.problem(one.check, "a day later", t);
        }
    }
}
