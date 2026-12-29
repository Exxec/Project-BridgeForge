package com.bridgeforge.probe;

import com.fs.starfarer.api.EveryFrameScript;
import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.combat.ShipAPI;
import com.fs.starfarer.api.combat.ShipHullSpecAPI;
import com.fs.starfarer.api.loading.HullModSpecAPI;
import com.fs.starfarer.api.campaign.CargoAPI;
import com.fs.starfarer.api.campaign.CargoStackAPI;
import com.fs.starfarer.api.campaign.SpecialItemData;
import com.fs.starfarer.api.campaign.CampaignClockAPI;
import com.fs.starfarer.api.campaign.CampaignFleetAPI;
import com.fs.starfarer.api.campaign.FactionAPI;
import com.fs.starfarer.api.campaign.LocationAPI;
import com.fs.starfarer.api.campaign.OrbitAPI;
import com.fs.starfarer.api.campaign.PlanetAPI;
import com.fs.starfarer.api.campaign.PlanetSpecAPI;
import com.fs.starfarer.api.campaign.RingBandAPI;
import com.fs.starfarer.api.campaign.SectorEntityToken;
import com.fs.starfarer.api.campaign.StarSystemAPI;
import com.fs.starfarer.api.campaign.SubmarketPlugin;
import com.fs.starfarer.api.campaign.econ.MarketAPI;
import com.fs.starfarer.api.campaign.econ.SubmarketAPI;
import com.fs.starfarer.api.fleet.FleetMemberAPI;
import com.fs.starfarer.api.fleet.FleetMemberType;
import com.fs.starfarer.api.combat.ShipVariantAPI;
import com.fs.starfarer.api.impl.campaign.fleets.FleetFactoryV3;
import com.fs.starfarer.api.impl.campaign.fleets.FleetParamsV3;
import com.fs.starfarer.api.impl.campaign.fleets.RouteManager;
import com.fs.starfarer.api.impl.campaign.ids.FleetTypes;
import com.fs.starfarer.api.impl.campaign.ids.Submarkets;

import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * Runs the campaign checks from REVIVAL_ASSURANCE_PLAN.md P3, once after
 * about one in-game day (real time is irrelevant under time compression, so
 * this is measured off the campaign clock, not off {@code advance}'s
 * seconds argument), then again every {@code campaign_interval_days} from
 * {@link ProbeConfig}.
 *
 * Registered as a transient script (not saved into the player's save) by
 * {@link BfProbeModPlugin}, which only does so behind {@link RigGate}.
 *
 * Every check is wrapped in try/catch(Throwable) so one broken check never
 * stops the others from running or reporting.
 */
public class CampaignProbeScript implements EveryFrameScript {

    // Well-known RC8 vanilla faction ids. The public API has no
    // "isVanillaFaction" query, so this small, explicit list stands in for
    // one; it only narrows which markets/fleets get flagged by the
    // non-vanilla-faction checks below, never which get skipped entirely.
    private static final Set<String> VANILLA_FACTIONS = new HashSet<String>(Arrays.asList(
            "hegemony", "tritachyon", "persean", "luddic_church", "luddic_path",
            "pirates", "independent", "derelict", "neutral", "player"
    ));

    private boolean done = false;
    private ProbeConfig config;
    // A boolean, not a -1 sentinel: campaign clock timestamps can be negative, and the old
    // "startTimestamp < 0" test re-armed the script every frame so no check ever ran
    // (live bug PRB-CAMPAIGN-01: 1519 campaign-armed lines in one session).
    private boolean started = false;
    private long startTimestamp = 0L;
    private long lastRunTimestamp = 0L;
    private boolean firstRunDone = false;
    // content-ids builds every mod variant once; repeating it each interval adds nothing.
    private boolean contentIdsChecked = false;
    // content-parity (77.17) compares the loaded game with the config once; it does not change between intervals.
    private boolean contentParityChecked = false;
    private final GeneExpressionProbe geneExpression = new GeneExpressionProbe();  // 0.3.7 (94.G6)
    private boolean stateAndBountiesChecked = false;  // 0.3.2: entity-state and bounty run once (bounty spawns fleets)

    @Override
    public boolean isDone() {
        return done;
    }

    @Override
    public boolean runWhilePaused() {
        return false;
    }

    @Override
    public void advance(float amount) {
        if (done) {
            return;
        }
        if (config == null) {
            try {
                config = ProbeConfig.load();
            } catch (Exception e) {
                ProbeLog.emit("config", ProbeLog.STATUS_FAIL, "bf_probe_config", "Could not load: " + e);
                done = true;
                return;
            }
        }

        CampaignClockAPI clock = Global.getSector().getClock();
        if (!started) {
            started = true;
            startTimestamp = clock.getTimestamp();
            // Heartbeat, so a log shows the probe was running even if no check window was reached.
            ProbeLog.emit("campaign-armed", ProbeLog.STATUS_INFO, "campaign",
                    "first checks after 1 in-game day, then every " + config.campaignIntervalDays
                    + " days; clockTimestamp=" + startTimestamp);
            // Setups apply after this first real campaign tick (roadmap P3b-C, extended by P3c-1)
            // -- deliberately not gated behind the 1-day threshold below, so rep/credits/ships/
            // fleets/jump are in place before the day-1 checks (and any human observation) happen.
            // This also runs on every load (transient scripts, including this one, are never
            // saved, so a fresh instance's first tick fires again after a save/reload), which is
            // what makes bf_probe_profile's "apply = every-load" work without any extra hook.
            runCheck("setup", new Runnable() {
                public void run() {
                    applyConfiguredSetups();
                }
            });
            runCheck(GeneChecks.CHECK, new Runnable() {
                public void run() {
                    try {
                        geneExpression.arm();
                    } catch (Exception e) {
                        throw new IllegalStateException(e);
                    }
                }
            });
            return;
        }

        if (!firstRunDone) {
            float days = clock.getElapsedDaysSince(startTimestamp);
            geneExpression.advance(days);
            if (days < 1f + geneExpression.extraDays()) {
                return;
            }
            firstRunDone = true;
            lastRunTimestamp = clock.getTimestamp();
            runAllChecks();
            if (config.saveAfterChecks) {
                // 0.2.26: CampaignUIAPI.cmdSave() (javap RC8 starfarer.api.jar, 2026-10-11).
                runCheck("save", new Runnable() {
                    public void run() {
                        boolean saved = Global.getSector().getCampaignUI().cmdSave();
                        ProbeLog.emit("save", saved ? ProbeLog.STATUS_INFO : ProbeLog.STATUS_FAIL, "campaign", "cmdSave returned " + saved);
                    }
                });
            }
            return;
        }

        if (clock.getElapsedDaysSince(lastRunTimestamp) >= config.campaignIntervalDays) {
            lastRunTimestamp = clock.getTimestamp();
            runAllChecks();
        }
    }

    /**
     * Roadmap P3c-1: if the rig-editable {@code bf_probe_profile} common file exists, parse it
     * and use ITS setups and apply mode INSTEAD of {@code bf_probe_config}'s own {@code setups}
     * (a present profile fully replaces the config's setups, never merges with them -- the
     * rationale is that the owner edits the rig file directly and expects it to be authoritative).
     * A missing or unparseable profile file falls back to the config's setups under the default
     * once-per-save mode, exactly like before P3c-1 existed.
     */
    private void applyConfiguredSetups() {
        List<String> setupsToApply = config.setups;
        String applyMode = ProbeProfile.APPLY_ONCE_PER_SAVE;
        if (Global.getSettings().fileExistsInCommon(ProbeFiles.PROFILE)) {
            String text = null;
            try {
                text = Global.getSettings().readTextFileFromCommon(ProbeFiles.PROFILE);
            } catch (java.io.IOException e) {
                ProbeLog.emit("profile", ProbeLog.STATUS_FAIL, "0",
                        "Could not read " + ProbeFiles.PROFILE + ": " + e);
            }
            if (text != null) {
                ProbeProfile profile = ProbeProfile.parse(text);
                if (profile != null) {
                    setupsToApply = profile.setups;
                    applyMode = profile.apply;
                }
            }
        }
        if (ProbeProfile.APPLY_EVERY_LOAD.equals(applyMode)) {
            ProbeSetup.applyAlways(setupsToApply);
        } else {
            ProbeSetup.applyOnce(setupsToApply);
        }
    }

    private void runAllChecks() {
        ProbeLog.start("campaign");
        // 0.2.17: a heartbeat of how many campaign days the run has covered, so `bridgeforge soak-report` can tell a
        // long soak run from a short one (the campaign clock is the only reliable measure; SpeedUp changes how fast
        // real time passes, not this).
        ProbeLog.emit("campaign-day", ProbeLog.STATUS_INFO, "clock",
                "daysSinceStart=" + Global.getSector().getClock().getElapsedDaysSince(startTimestamp));
        runCheck("rings-orbits", new Runnable() {
            public void run() {
                checkRingsAndOrbits();
            }
        });
        runCheck("faction-known-lists", new Runnable() {
            public void run() {
                checkFactionKnownLists();
            }
        });
        runCheck("faction-fleet-gen", new Runnable() {
            public void run() {
                checkFactionFleetGeneration();
            }
        });
        runCheck("submarket-stock", new Runnable() {
            public void run() {
                checkSubmarketStock();
            }
        });
        runCheck("fleet-presence", new Runnable() {
            public void run() {
                checkFleetPresence();
            }
        });
        runCheck("market-star-system", new Runnable() {
            public void run() {
                checkMarketStarSystems();
            }
        });
        runCheck("tracked-entities", new Runnable() {
            public void run() {
                checkTrackedEntities();
            }
        });
        runCheck("planet-specs", new Runnable() {
            public void run() {
                checkPlanetSpecs();
            }
        });
        runCheck("content-ids", new Runnable() {
            public void run() {
                checkContentIds();
            }
        });
        if (!contentParityChecked) {
            contentParityChecked = true;
            runCheck("content-parity", new Runnable() {
                public void run() {
                    try {
                        ContentParityProbe.run();
                    } catch (Exception e) {
                        throw new IllegalStateException(e);
                    }
                }
            });
        }
        runCheck("campaign-layout", new Runnable() {
            public void run() {
                checkCampaignLayout();
            }
        });
        if (!stateAndBountiesChecked) {
            stateAndBountiesChecked = true;
            runCheck("entity-state", new Runnable() {
                public void run() {
                    try {
                        EntityStateProbe.run();
                    } catch (Exception e) {
                        throw new IllegalStateException(e);
                    }
                }
            });
            runCheck(GeneChecks.CHECK, new Runnable() {
                public void run() {
                    try {
                        geneExpression.run();
                    } catch (Exception e) {
                        throw new IllegalStateException(e);
                    }
                }
            });
            runCheck("bounty", new Runnable() {
                public void run() {
                    try {
                        BountyProbe.run();
                    } catch (Exception e) {
                        throw new IllegalStateException(e);
                    }
                }
            });
        }
        runCheck("mission-fleets", new Runnable() {
            public void run() {
                checkMissionFleets();
            }
        });
        runCheck("class-sweep", new Runnable() {
            public void run() {
                checkClassSweep();
            }
        });
        runCheck("hullmod-descriptions", new Runnable() {
            public void run() {
                HullModDescriptionProbe.run();
            }
        });
        runCheck("market-supply", new Runnable() {
            public void run() {
                checkMarketSupply();
            }
        });
        runCheck("faction-economy", new Runnable() {
            public void run() {
                checkFactionEconomy();
            }
        });
        ProbeLog.end("campaign");
        ProbeDone.campaignEnded();
    }

    private void runCheck(String name, Runnable check) {
        try {
            check.run();
            ProbeExercised.afterCheck(name, config);
        } catch (Throwable t) {
            ProbeLog.emit(name, ProbeLog.STATUS_FAIL, name,
                    t.getClass().getName() + ": " + t.getMessage());
        }
    }

    // ---- ring bands / orbits ---------------------------------------------------------

    private void checkRingsAndOrbits() {
        int checked = 0;
        int bad = 0;
        for (StarSystemAPI system : Global.getSector().getStarSystems()) {
            for (SectorEntityToken entity : system.getAllEntities()) {
                OrbitAPI orbit = entity.getOrbit();
                if (orbit == null) {
                    continue;
                }
                checked++;
                float period = orbit.getOrbitalPeriod();
                if (!isFinite(period)) {
                    bad++;
                    ProbeLog.emit("rings-orbits", ProbeLog.STATUS_FAIL,
                            system.getBaseName() + "/" + entity.getId(),
                            "Non-finite orbital period: " + period);
                }
            }
            List<RingBandAPI> ringBands = system.getEntities(RingBandAPI.class);
            for (RingBandAPI ring : ringBands) {
                checked++;
                float middleRadius = ring.getMiddleRadius();
                float bandWidth = ring.getBandWidthInEngine();
                float orbitDays = ring.getOrbitDays();
                if (!isFinite(middleRadius) || !isFinite(bandWidth) || !isFinite(orbitDays)) {
                    bad++;
                    ProbeLog.emit("rings-orbits", ProbeLog.STATUS_FAIL,
                            system.getBaseName() + "/" + ring.getId(),
                            "Non-finite ring values: middleRadius=" + middleRadius
                                    + " bandWidth=" + bandWidth + " orbitDays=" + orbitDays);
                }
            }
        }
        if (bad == 0) {
            ProbeLog.emit("rings-orbits", ProbeLog.STATUS_OK, "sector", checked + " orbits/rings checked, all finite");
        }
    }

    private static boolean isFinite(float value) {
        return !Float.isNaN(value) && !Float.isInfinite(value);
    }

    // ---- faction known lists ----------------------------------------------------------

    private Set<String> factionsWithMarkets() {
        Set<String> result = new HashSet<String>();
        for (MarketAPI market : Global.getSector().getEconomy().getMarketsCopy()) {
            String factionId = market.getFactionId();
            if (factionId != null) {
                result.add(factionId);
            }
        }
        return result;
    }

    /**
     * The target mod's own non-vanilla factions that own no market. The market-driven checks never
     * saw them: in live run EX-7, Exigency's market-less faction had 0 fleets for ~20 days, unreported.
     */
    private Set<String> modFactionsWithoutMarkets(Set<String> withMarkets) {
        Set<String> result = new HashSet<String>();
        for (String factionId : config.factions) {
            if (!VANILLA_FACTIONS.contains(factionId) && !withMarkets.contains(factionId)
                    && Global.getSector().getFaction(factionId) != null) {
                result.add(factionId);
            }
        }
        return result;
    }

    private void checkFactionKnownLists() {
        Set<String> factionsToCheck = factionsWithMarkets();
        factionsToCheck.addAll(modFactionsWithoutMarkets(factionsToCheck));
        for (String factionId : factionsToCheck) {
            FactionAPI faction = Global.getSector().getFaction(factionId);
            if (faction == null) {
                continue;
            }
            int ships = faction.getKnownShips().size();
            int weapons = faction.getKnownWeapons().size();
            int fighters = faction.getKnownFighters().size();
            // 0.2.12: a mod faction knowing only vanilla hulls (Exigency's knownShips [exigency_bp, base_bp] with no
            // hull tagged exigency_bp, 2026-10-04) has ships > 0 but none of its own: count the mod's own.
            // 0.3.20: the mod that has the faction, not the config's name, which in a group run is no mod's id.
            String owner = config.factions.contains(factionId) ? ProbeExercised.ownerOf("factions", factionId) : null;
            if (owner != null && modDefinesHulls(owner)) {
                int own = 0;
                for (String hullId : faction.getKnownShips()) {
                    ShipHullSpecAPI hull = Global.getSettings().getHullSpec(hullId);
                    if (hull != null && hull.getSourceMod() != null && owner.equals(hull.getSourceMod().getId())) {
                        own++;
                    }
                }
                if (own == 0) {
                    ProbeLog.emit("faction-known-lists", ProbeLog.STATUS_WARN, factionId,
                            "knows none of " + owner + "'s own ships (knownShips=" + ships + ")");
                }
            }
            if (ships == 0 || weapons == 0) {
                ProbeLog.emit("faction-known-lists", ProbeLog.STATUS_WARN, factionId,
                        "knownShips=" + ships + " knownWeapons=" + weapons + " knownFighters=" + fighters);
            } else if (fighters == 0) {
                // 0.3.11 (88.23): no known fighter matters only to a faction that knows a hull with fighter bays.
                String carrier = firstHullWithBays(faction);
                ProbeLog.emit("faction-known-lists", carrier == null ? ProbeLog.STATUS_OK : ProbeLog.STATUS_WARN, factionId,
                        "knownShips=" + ships + " knownWeapons=" + weapons + " knownFighters=0, "
                                + (carrier == null ? "and no known hull has fighter bays" : "but " + carrier + " has fighter bays"));
            } else {
                ProbeLog.emit("faction-known-lists", ProbeLog.STATUS_OK, factionId,
                        "knownShips=" + ships + " knownWeapons=" + weapons + " knownFighters=" + fighters);
            }
        }
    }

    /**
     * 0.2.8 (ROADMAP item 29.2, from Legacy of Arkgneisis's loa_randtest): build one medium patrol for each of the
     * target mod's own factions with RC8's own generator, the way the game makes its fleets. That tests the
     * faction's doctrine, known ships and autofit together; hand-made variants alone do not. The fleet is never
     * spawned into the sector. FleetParamsV3 fields and FleetFactoryV3.createFleet checked with javap, 2026-09-27.
     */
    private void checkFactionFleetGeneration() {
        Set<String> toBuild = new HashSet<String>();
        for (String factionId : config.factions) {
            if (!VANILLA_FACTIONS.contains(factionId)) {
                toBuild.add(factionId);
            }
        }
        // 0.2.9 (GRP-8, 2026-09-28): a mod that only patches a faction (Amogus-Shipyards' hegemony.faction adds its
        // ships to the Hegemony) had nothing checked; build the patched factions' fleets as well.
        toBuild.addAll(config.patchedFactions);
        for (String factionId : config.factions) {
            if (!toBuild.contains(factionId)) {
                ProbeLog.emit("faction-fleet-gen", ProbeLog.STATUS_INFO, factionId,
                        "not checked: the mod has its own file for this vanilla faction, whose fleets the probe does not build");
            }
        }
        for (String factionId : toBuild) {
            ProbeExercised.asked("fleets", factionId);
            FactionAPI generated = Global.getSector().getFaction(factionId);
            if (generated == null) {
                emitFactionNotLoaded(factionId);
                continue;
            }
            if (generated.getKnownShips().isEmpty()) {
                // 0.2.10: a faction with no known ships fields no fleets by design (Exigency's mysterious_contact).
                ProbeLog.emit("faction-fleet-gen", ProbeLog.STATUS_INFO, factionId, "skipped: the faction knows no ships");
                continue;
            }
            // 0.2.14: a faction whose cheapest known hull costs more fleet points than the test budget cannot field a
            // patrol of this size by design (Ironclads' ROCK, one 100-point monster hull; GRP10W-20261005).
            float cheapest = Float.MAX_VALUE;
            for (String hullId : generated.getKnownShips()) {
                ShipHullSpecAPI hull = Global.getSettings().getHullSpec(hullId);
                if (hull != null && hull.getFleetPoints() > 0 && hull.getFleetPoints() < cheapest) {
                    cheapest = hull.getFleetPoints();
                }
            }
            if (cheapest != Float.MAX_VALUE && cheapest > 60f) {
                ProbeLog.emit("faction-fleet-gen", ProbeLog.STATUS_INFO, factionId, "skipped: the cheapest known hull costs "
                        + cheapest + " fleet points, more than the 60-point test patrol");
                continue;
            }
            try {
                // 0.2.20: a doctrine that favours big ships (Magellan's Star Tigers, shipSize 5) can afford nothing at 60
                // points and still field fleets in the game; retry with larger budgets before calling the patrol empty
                // (GRP5A-20261006). The first budget that builds a fleet is reported.
                float[] budgets = new float[] {60f, 120f, 240f, 480f};
                int members = 0;
                float builtAt = 0f;
                for (float budget : budgets) {
                    FleetParamsV3 params = new FleetParamsV3();
                    params.factionId = factionId;
                    params.fleetType = FleetTypes.PATROL_MEDIUM;
                    params.combatPts = budget;
                    params.quality = 1f;
                    params.qualityOverride = Float.valueOf(1f);
                    params.ignoreMarketFleetSizeMult = Boolean.TRUE;
                    params.random = new java.util.Random(1L);
                    CampaignFleetAPI fleet = FleetFactoryV3.createFleet(params);
                    members = fleet == null ? 0 : fleet.getFleetData().getNumMembers();
                    if (members > 0) {
                        builtAt = budget;
                        break;
                    }
                }
                int priorityMembers = members == 0 ? membersInPriorityMode(factionId) : 0;
                if (members > 0 || priorityMembers > 0) {
                    ProbeExercised.answered("fleets", factionId);
                }
                if (priorityMembers > 0) {
                    ProbeLog.emit("faction-fleet-gen", ProbeLog.STATUS_WARN, factionId, priorityMembers
                            + " member(s) when the faction's own ships are asked for, none as imports: its shipsWhenImporting"
                            + " list names no ship it knows, so a fleet without a market of this faction is empty unless"
                            + " the mod sets the ship pick mode");
                } else if (members == 0) {
                    ProbeLog.emit("faction-fleet-gen", ProbeLog.STATUS_FAIL, factionId,
                            "FleetFactoryV3 built an empty " + FleetTypes.PATROL_MEDIUM + " at 60 to 480 points (doctrine or known ships unusable)");
                    diagnoseEmptyFleet(generated, factionId);
                } else {
                    ProbeLog.emit("faction-fleet-gen", ProbeLog.STATUS_OK, factionId,
                            members + " member(s) in a generated " + FleetTypes.PATROL_MEDIUM
                                    + (builtAt > 60f ? " (needed " + (int) builtAt + " points: the doctrine favours large ships)" : ""));
                }
            } catch (Throwable t) {
                ProbeLog.emit("faction-fleet-gen", ProbeLog.STATUS_FAIL, factionId,
                        "FleetFactoryV3.createFleet threw " + t.getClass().getName() + ": " + t.getMessage());
            }
        }
    }

    /**
     * 0.3.20 (106.3 area 8): a configured faction the sector lacks had no line at all, and was counted as tested. A mod's own
     * faction is a warning: its .faction file is there and data/world/factions/factions.csv may not name it. A faction the mod
     * only patches is information: 57 of 361 passing runs had one, and each belongs to a mod that was not enabled, or is unused.
     */
    private void emitFactionNotLoaded(String factionId) {
        boolean own = config.factions.contains(factionId);
        ProbeLog.emit("faction-fleet-gen", own ? ProbeLog.STATUS_WARN : ProbeLog.STATUS_INFO, factionId, own
                ? "not checked: the mod has this faction's file but the faction is not in the sector (is it in factions.csv?)"
                : "not checked: the mod patches this faction, which is not in the sector (no enabled mod adds it)");
    }

    /**
     * 0.3.18: the test patrol has no market, and Misc.getShipPickMode then returns IMPORTED, which draws only on ships in the
     * faction's shipsWhenImporting (Faction.getBaseValidEntries, javap of RC10, 2026-12-27) and never falls back to its other
     * ships. Magellan Plus 1.3's Skytigers list the parent faction's ships there and none of their own, so they were empty in
     * every test although their shop asks for PRIORITY_THEN_ALL and is stocked.
     */
    private int membersInPriorityMode(String factionId) {
        FleetParamsV3 params = new FleetParamsV3();
        params.factionId = factionId;
        params.fleetType = FleetTypes.PATROL_MEDIUM;
        params.combatPts = 480f;
        params.quality = 1f;
        params.qualityOverride = Float.valueOf(1f);
        params.ignoreMarketFleetSizeMult = Boolean.TRUE;
        params.modeOverride = FactionAPI.ShipPickMode.PRIORITY_THEN_ALL;
        params.random = new java.util.Random(1L);
        CampaignFleetAPI fleet = FleetFactoryV3.createFleet(params);
        return fleet == null ? 0 : fleet.getFleetData().getNumMembers();
    }

    /**
     * 0.2.18: say WHY a faction's generated patrol is empty. Exipirated (Exigency 0.8) built an empty patrol in the probe
     * while the game's own managers fielded Exipirated fleets from a market. Two causes to separate: the faction's ship
     * roles have no variants (a role table that never mentions its hulls), or the probe's market-less, quality-1 patrol
     * differs from a real market patrol. API (javap RC8, 2026-10-06): FactionAPI.getVariantsForRole(String),
     * getKnownShips(); FleetParamsV3(MarketAPI, Vector2f, String, Float, String, float x7) as the mods call it.
     */
    private void diagnoseEmptyFleet(FactionAPI faction, String factionId) {
        StringBuilder roles = new StringBuilder();
        for (String role : new String[] {"combatSmall", "combatMedium", "combatLarge", "combatCapital", "fastAttack",
                "escortSmall", "escortMedium", "carrierSmall", "carrierMedium", "carrierLarge", "freighterSmall"}) {
            Set<String> variants = faction.getVariantsForRole(role);
            roles.append(role).append('=').append(variants == null ? 0 : variants.size()).append(' ');
        }
        ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId,
                "knownShips=" + faction.getKnownShips().size() + "; variants per role: " + roles.toString().trim());
        // 0.2.19: name the variants and the known hulls, so a one-variant role table can be traced to its source file.
        for (String role : new String[] {"combatSmall", "combatMedium", "combatLarge", "fastAttack", "carrierMedium"}) {
            Set<String> variants = faction.getVariantsForRole(role);
            ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId,
                    "role " + role + " variants: " + (variants == null ? "none" : variants.toString()));
        }
        ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId,
                "known ships: " + new java.util.TreeSet<String>(faction.getKnownShips()).toString());
        // 0.2.20 (Magellan's Star Tigers, GRP5B-20261006: roles resolve to variants, yet no patrol builds at 60 to 480
        // points): create every resolved variant as a fleet member on its own, report the doctrine, and try the other
        // patrol sizes, so the cause is named in one run.
        try {
            com.fs.starfarer.api.campaign.FactionDoctrineAPI doctrine = faction.getDoctrine();
            ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId,
                    "doctrine: warships=" + doctrine.getWarships() + " carriers=" + doctrine.getCarriers() + " phaseShips="
                            + doctrine.getPhaseShips() + " numShips=" + doctrine.getNumShips() + " shipSize=" + doctrine.getShipSize());
        } catch (Throwable t) {
            ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId, "doctrine unreadable: " + t);
        }
        Set<String> tried = new java.util.TreeSet<String>();
        for (String role : new String[] {"combatSmall", "combatMedium", "combatLarge", "combatCapital", "fastAttack",
                "escortSmall", "escortMedium", "carrierSmall", "carrierMedium", "carrierLarge"}) {
            Set<String> variants = faction.getVariantsForRole(role);
            if (variants != null) {
                tried.addAll(variants);
            }
        }
        for (String variantId : tried) {
            try {
                FleetMemberAPI member = Global.getFactory().createFleetMember(FleetMemberType.SHIP, variantId);
                ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId, "variant " + variantId + " as a fleet member: "
                        + (member == null ? "null" : "ok, hull " + member.getHullId() + ", fleet points " + member.getFleetPointCost()));
            } catch (Throwable t) {
                ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId,
                        "variant " + variantId + " as a fleet member threw " + t.getClass().getName() + ": " + t.getMessage());
            }
        }
        for (String type : new String[] {FleetTypes.PATROL_SMALL, FleetTypes.PATROL_LARGE, FleetTypes.PATROL_MEDIUM}) {
            try {
                FleetParamsV3 other = new FleetParamsV3();
                other.factionId = factionId;
                other.fleetType = type;
                other.combatPts = 480f;
                other.quality = 1f;
                other.qualityOverride = Float.valueOf(1f);
                other.ignoreMarketFleetSizeMult = Boolean.TRUE;
                other.random = new java.util.Random(2L);
                CampaignFleetAPI fleet = FleetFactoryV3.createFleet(other);
                ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId, type + " at 480 points: "
                        + (fleet == null ? 0 : fleet.getFleetData().getNumMembers()) + " member(s)");
            } catch (Throwable t) {
                ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId,
                        type + " at 480 points threw " + t.getClass().getName() + ": " + t.getMessage());
            }
        }
        MarketAPI own = null;
        for (MarketAPI market : Global.getSector().getEconomy().getMarketsCopy()) {
            if (factionId.equals(market.getFactionId())) {
                own = market;
                break;
            }
        }
        if (own == null) {
            ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId, "no market of this faction to test a market patrol");
            return;
        }
        try {
            CampaignFleetAPI fleet = FleetFactoryV3.createFleet(new FleetParamsV3(own, null, factionId, Float.valueOf(-1f),
                    FleetTypes.PATROL_LARGE, 120f, 0f, 0f, 0f, 0f, 0f, 0f));
            int members = fleet == null ? 0 : fleet.getFleetData().getNumMembers();
            ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId,
                    "market patrol from " + own.getId() + " (patrolLarge, 120 points, quality -1): " + members + " member(s)");
        } catch (Throwable t) {
            ProbeLog.emit("faction-fleet-gen-diag", ProbeLog.STATUS_INFO, factionId,
                    "market patrol threw " + t.getClass().getName() + ": " + t.getMessage());
        }
    }

    // ---- submarket stock -----------------------------------------------------------

    private void checkSubmarketStock() {
        for (MarketAPI market : Global.getSector().getEconomy().getMarketsCopy()) {
            String factionId = market.getFactionId();
            boolean nonVanilla = factionId != null && !VANILLA_FACTIONS.contains(factionId);
            for (SubmarketAPI submarket : market.getSubmarketsCopy()) {
                SubmarketPlugin plugin = submarket.getPlugin();
                if (plugin == null) {
                    continue;
                }
                // Storage is the player's own locker, empty until used. Live runs EX-B5/B6/EX-7
                // flagged every market's storage as missing stock.
                if (Submarkets.SUBMARKET_STORAGE.equals(submarket.getSpecId())) {
                    continue;
                }
                ProbeExercised.asked("submarkets", market.getId() + "/" + submarket.getSpecId());
                try {
                    plugin.updateCargoPrePlayerInteraction();
                } catch (Throwable t) {
                    ProbeLog.emit("submarket-stock", ProbeLog.STATUS_FAIL,
                            market.getId() + "/" + submarket.getSpecId(),
                            "updateCargoPrePlayerInteraction threw " + t.getClass().getName() + ": " + t.getMessage());
                    continue;
                }
                ProbeExercised.answered("submarkets", market.getId() + "/" + submarket.getSpecId());
                boolean relevantKind = plugin.isOpenMarket() || plugin.isMilitaryMarket() || plugin.isBlackMarket();
                if (!nonVanilla || !relevantKind) {
                    continue;
                }
                com.fs.starfarer.api.campaign.FleetDataAPI mothballed = submarket.getCargo().getMothballedShips();
                int shipCount = mothballed == null ? 0 : mothballed.getNumMembers();
                int weaponStacks = submarket.getCargo().getWeapons().size();
                String subject = market.getId() + "/" + submarket.getSpecId();
                if (shipCount == 0 || weaponStacks == 0) {
                    ProbeLog.emit("submarket-stock", ProbeLog.STATUS_WARN, subject,
                            "ships=" + shipCount + " weaponStacks=" + weaponStacks + " faction=" + factionId);
                } else {
                    ProbeLog.emit("submarket-stock", ProbeLog.STATUS_OK, subject,
                            "ships=" + shipCount + " weaponStacks=" + weaponStacks);
                }
            }
        }
    }

    // ---- fleet presence per faction -------------------------------------------------

    /**
     * 0.3.11 (88.23): RouteManager routes per faction. A route's fleet is spawned only near the player (RC8-41), so a faction
     * with patrols on routes has 0 fleets on day 1. The memory key is read first: RouteManager.getInstance() makes a manager,
     * and stores it in the sector, when there is none (javap of RC10, 2026-12-24).
     */
    private java.util.Map<String, Integer> routesByFaction() {
        java.util.Map<String, Integer> routes = new java.util.HashMap<String, Integer>();
        if (!(Global.getSector().getMemoryWithoutUpdate().get("$core_routeManager") instanceof RouteManager)) {
            return routes;
        }
        for (RouteManager.RouteData route : RouteManager.getInstance().getRoutes()) {
            String factionId = route.getFactionId();
            if (factionId != null) {
                Integer current = routes.get(factionId);
                routes.put(factionId, current == null ? 1 : current + 1);
            }
        }
        return routes;
    }

    private static String firstHullWithBays(FactionAPI faction) {
        for (String hullId : new java.util.TreeSet<String>(faction.getKnownShips())) {
            ShipHullSpecAPI hull = Global.getSettings().getHullSpec(hullId);
            if (hull != null && hull.getFighterBays() > 0) {
                return hullId;
            }
        }
        return null;
    }

    private void checkFleetPresence() {
        Set<String> factionsWithMarkets = factionsWithMarkets();
        java.util.Map<String, Integer> routes = routesByFaction();
        java.util.Map<String, Integer> counts = new java.util.HashMap<String, Integer>();
        for (LocationAPI location : Global.getSector().getAllLocations()) {
            for (CampaignFleetAPI fleet : location.getFleets()) {
                FactionAPI faction = fleet.getFaction();
                if (faction == null) {
                    continue;
                }
                Integer current = counts.get(faction.getId());
                counts.put(faction.getId(), current == null ? 1 : current + 1);
            }
        }
        for (String factionId : factionsWithMarkets) {
            Integer count = counts.get(factionId);
            int n = count == null ? 0 : count;
            Integer waiting = routes.get(factionId);
            if (n == 0 && waiting != null) {
                // INFO, not OK: a route may be a trade convoy, or have a spawner that returns no fleet.
                ProbeLog.emit("fleet-presence", ProbeLog.STATUS_INFO, factionId,
                        "0 fleets in the sector, " + waiting + " route(s) that may spawn one near the player");
            } else if (n == 0) {
                ProbeLog.emit("fleet-presence", ProbeLog.STATUS_WARN, factionId, "0 fleets in the sector and no route for one");
            } else {
                ProbeLog.emit("fleet-presence", ProbeLog.STATUS_OK, factionId, n + " fleets in the sector");
            }
        }
        // INFO, not WARN: some mod factions legitimately field no fleets (contacts, story factions).
        // The count is the evidence; a scenario or the reviewer decides whether 0 is wrong.
        for (String factionId : modFactionsWithoutMarkets(factionsWithMarkets)) {
            Integer count = counts.get(factionId);
            int n = count == null ? 0 : count;
            ProbeLog.emit("fleet-presence", ProbeLog.STATUS_INFO, factionId,
                    n + " fleets in the sector (mod faction, no markets)");
        }
    }

    // ---- tracked custom entities -----------------------------------------------------

    // ---- markets with no star system (0.2.16, ROADMAP item 58) -----------------------------------
    //
    // Nexerelin builds every raid/invasion intel from MarketAPI.getStarSystem() and hands it to RaidIntel,
    // whose getETA reads system.getHyperspaceAnchor(). A market whose entity floats in hyperspace has no star
    // system, so the intel threw NullPointerException (Exigency's Avesta, owner crash log 2026-10-06; javap of
    // RaidIntel and Nexerelin 0.12.2d's OffensiveFleetIntel). API evidence (javap RC8, 2026-10-06):
    // MarketAPI.getStarSystem/getPrimaryEntity/getContainingLocation/isHidden, LocationAPI.isHyperspace,
    // ModManagerAPI.isModEnabled. FAIL when Nexerelin is enabled (the crash needs it), WARN otherwise.

    private void checkMarketStarSystems() {
        boolean nexerelin = Global.getSettings().getModManager().isModEnabled("nexerelin");
        int bad = 0;
        for (MarketAPI market : Global.getSector().getEconomy().getMarketsCopy()) {
            if (market.getStarSystem() != null) {
                continue;
            }
            SectorEntityToken entity = market.getPrimaryEntity();
            LocationAPI location = market.getContainingLocation();
            String where = entity == null ? "no primary entity"
                    : "entity " + entity.getId() + " in " + (location == null ? "no location" : location.getName());
            bad++;
            ProbeLog.emit("market-star-system", nexerelin ? ProbeLog.STATUS_FAIL : ProbeLog.STATUS_WARN, market.getId(),
                    where + "; MarketAPI.getStarSystem() is null"
                    + (nexerelin ? ", so a Nexerelin raid or invasion targeting it throws in RaidIntel.getETA"
                    : "; harmful if Nexerelin is enabled"));
        }
        if (bad == 0) {
            ProbeLog.emit("market-star-system", ProbeLog.STATUS_OK, "markets", "every market has a star system");
        }
    }

    private void checkTrackedEntities() {
        for (String entityId : config.trackEntities) {
            SectorEntityToken entity = Global.getSector().getEntityById(entityId);
            if (entity == null) {
                ProbeLog.emit("tracked-entities", ProbeLog.STATUS_WARN, entityId, "not found in sector");
                continue;
            }
            org.lwjgl.util.vector.Vector2f loc = entity.getLocation();
            ProbeLog.emit("tracked-entities", ProbeLog.STATUS_INFO, entityId,
                    "x=" + loc.x + " y=" + loc.y);
        }
    }

    // ---- the mod's own variant and wing ids (ROADMAP P14 item 49) ---------------------
    //
    // Runtime ground truth for what the scanner can only infer: does the game itself resolve every
    // variant and wing id the mod defines? API evidence (RC8): SettingsAPI.doesVariantExist(String)
    // and getFighterWingSpec(String) are both called by RevenantLib 1.2.0+bf.1's RC8-built jar
    // (constant-pool Methodrefs, read 2026-09-24); Global.getFactory().createFleetMember(SHIP, id) is
    // ProbeSetup's own, live-run call. Building the member also resolves the variant's hull, weapons
    // and hull mods; fittedProblem then looks each fitted id up directly (0.2.3).

    private void checkContentIds() {
        if (contentIdsChecked) {
            return;
        }
        contentIdsChecked = true;
        int failed = 0;
        for (String variantId : config.contentShipVariants) {
            String problem = variantProblem(variantId, true);
            if (problem == null) {
                problem = hullProblem(variantId, config.contentShipHulls.get(variantId));
            }
            failed += reportContent("variant", "hulls_built", variantId, problem);
        }
        for (String variantId : config.contentOtherVariants) {
            failed += reportContent("variant", "variants_resolved", variantId, variantProblem(variantId, false));
        }
        for (String wingId : config.contentWings) {
            failed += reportContent("wing", "wings_resolved", wingId, wingProblem(wingId));
        }
        for (String itemId : config.contentSpecialItems) {
            failed += reportContent("item", "items", itemId, specialItemProblem(itemId));
        }
        int total = config.contentShipVariants.size() + config.contentOtherVariants.size() + config.contentWings.size()
                + config.contentSpecialItems.size();
        ProbeLog.emit("content-ids", failed == 0 ? ProbeLog.STATUS_OK : ProbeLog.STATUS_FAIL, "all-content",
                "checked=" + total + " failed=" + failed + " ship-variants built=" + config.contentShipVariants.size());
    }

    private final java.util.Map<String, Boolean> definesHulls = new java.util.HashMap<String, Boolean>();

    private boolean modDefinesHulls(String modId) {
        Boolean known = definesHulls.get(modId);
        if (known == null) {
            known = Boolean.FALSE;
            for (ShipHullSpecAPI hull : Global.getSettings().getAllShipHullSpecs()) {
                if (hull.getSourceMod() != null && modId.equals(hull.getSourceMod().getId())) {
                    known = Boolean.TRUE;
                    break;
                }
            }
            definesHulls.put(modId, known);
        }
        return known;
    }

    // ---- 0.2.12 sweeps (ROADMAP 46) ----------------------------------------------------

    /** Every fleet member the mod's missions name must resolve (Ironclads' missions named 21 variants that never
     *  shipped: a Fatal at mission start). Existence only: a mission builds them itself. */
    private void checkMissionFleets() {
        int failed = 0;
        for (String variantId : config.missionShips) {
            failed += reportContent("mission-variant", "missions", variantId, Global.getSettings().doesVariantExist(variantId) ? null : "doesVariantExist=false");
        }
        for (String wingId : config.missionWings) {
            failed += reportContent("mission-wing", "missions", wingId, wingProblem(wingId));
        }
        ProbeLog.emit("mission-fleets", failed == 0 ? ProbeLog.STATUS_OK : ProbeLog.STATUS_FAIL, "all-missions",
                "checked=" + (config.missionShips.size() + config.missionWings.size()) + " failed=" + failed);
    }

    /** Load each top-level class of the target jar through the game's own script class loader (public API: the
     *  sandbox forbids reflection, so no member resolution). A missing superclass, interface or class the jar needs
     *  to load surfaces here, in the campaign, instead of when a player reaches that code. */
    private void checkClassSweep() {
        ClassLoader loader = Global.getSettings().getScriptClassLoader();
        int failed = 0;
        for (String name : config.classSweep) {
            ProbeExercised.asked("classes", name);
            try {
                loader.loadClass(name);
                ProbeExercised.answered("classes", name);
            } catch (Throwable t) {
                failed++;
                ProbeLog.emit("class-sweep", ProbeLog.STATUS_FAIL, name, t.getClass().getName() + ": " + t.getMessage());
            }
        }
        ProbeLog.emit("class-sweep", failed == 0 ? ProbeLog.STATUS_OK : ProbeLog.STATUS_FAIL, "all-classes",
                "loaded=" + (config.classSweep.size() - failed) + " failed=" + failed);
    }

    // ---- 0.2.25: does anything supply the mod's commodities? ------------------------------------------
    //
    // Doc's Needless Economic Expansion Pack's food (dneep_grain and the rest) vanished with Ashes of the Domain, whose farms
    // replace vanilla "farming" under other ids; the probe passed because nothing looked at the economy (2026-10-11). For each
    // commodity the mod adds, count the markets whose functional industries supply and demand it, naming the supplying
    // industries. Demand with no supply anywhere is a FAIL. An expectation "commodity@industry" FAILs unless some market's
    // industry of that id supplies it. API (javap RC8 starfarer.api.jar, 2026-10-11): MarketAPI.getIndustries,
    // Industry.getId/isFunctional/getAllSupply/getAllDemand, MutableCommodityQuantity.getCommodityId/getQuantity.

    private void checkMarketSupply() {
        Set<String> commodities = new java.util.TreeSet<String>(config.modCommodities);
        for (String expectation : config.expectSupply) {
            int at = expectation.indexOf('@');
            if (at > 0) {
                commodities.add(expectation.substring(0, at));
            } else {
                ProbeLog.emit("market-supply", ProbeLog.STATUS_WARN, expectation, "not checked: an expectation is commodity@industry");
            }
        }
        if (commodities.isEmpty()) {
            return;
        }
        java.util.Map<String, java.util.Map<String, Integer>> suppliers = new java.util.HashMap<String, java.util.Map<String, Integer>>();
        java.util.Map<String, Integer> supplyMarkets = new java.util.HashMap<String, Integer>();
        java.util.Map<String, Integer> demandMarkets = new java.util.HashMap<String, Integer>();
        java.util.Map<String, Integer> totals = new java.util.HashMap<String, Integer>();
        Set<String> industriesPresent = new HashSet<String>();
        for (MarketAPI market : Global.getSector().getEconomy().getMarketsCopy()) {
            for (com.fs.starfarer.api.campaign.econ.Industry industry : market.getIndustries()) {
                industriesPresent.add(industry.getId());
            }
            for (String commodity : commodities) {
                boolean supplied = false;
                boolean demanded = false;
                for (com.fs.starfarer.api.campaign.econ.Industry industry : market.getIndustries()) {
                    int supply = quantity(industry.getAllSupply(), commodity);
                    if (supply > 0 && industry.isFunctional()) {
                        supplied = true;
                        increment(totals, commodity, supply);
                        java.util.Map<String, Integer> byIndustry = suppliers.get(commodity);
                        if (byIndustry == null) {
                            byIndustry = new java.util.TreeMap<String, Integer>();
                            suppliers.put(commodity, byIndustry);
                        }
                        increment(byIndustry, industry.getId(), 1);
                    }
                    if (quantity(industry.getAllDemand(), commodity) > 0) {
                        demanded = true;
                    }
                }
                if (supplied) {
                    increment(supplyMarkets, commodity, 1);
                }
                if (demanded) {
                    increment(demandMarkets, commodity, 1);
                }
            }
        }
        int failed = 0;
        for (String commodity : commodities) {
            int supplied = count(supplyMarkets, commodity);
            int demanded = count(demandMarkets, commodity);
            String detail = "supplied in " + supplied + " market(s), total " + count(totals, commodity) + ", by "
                    + (suppliers.containsKey(commodity) ? suppliers.get(commodity).toString() : "{}") + "; demanded in " + demanded + " market(s)";
            if (demanded > 0 && supplied == 0) {
                failed++;
                ProbeLog.emit("market-supply", ProbeLog.STATUS_FAIL, commodity, detail + ": demand with no supply anywhere");
            } else {
                ProbeLog.emit("market-supply", ProbeLog.STATUS_INFO, commodity, detail);
            }
        }
        for (String expectation : config.expectSupply) {
            int at = expectation.indexOf('@');
            if (at <= 0) {
                continue;
            }
            String commodity = expectation.substring(0, at);
            String industryId = expectation.substring(at + 1);
            java.util.Map<String, Integer> byIndustry = suppliers.get(commodity);
            int markets = byIndustry == null ? 0 : count(byIndustry, industryId);
            if (markets > 0) {
                ProbeLog.emit("market-supply", ProbeLog.STATUS_OK, expectation, industryId + " supplies " + commodity + " in " + markets + " market(s)");
            } else {
                failed++;
                ProbeLog.emit("market-supply", ProbeLog.STATUS_FAIL, expectation, industriesPresent.contains(industryId)
                        ? industryId + " runs in the sector but supplies no " + commodity
                        : "no market runs " + industryId + " (the setup that should add it did not)");
                diagnoseSupply(industryId);
            }
        }
        ProbeLog.emit("market-supply", failed == 0 ? ProbeLog.STATUS_OK : ProbeLog.STATUS_FAIL, "commodities",
                "checked=" + commodities.size() + " expectations=" + config.expectSupply.size() + " failed=" + failed);
    }

    // ---- 0.2.27: what economy the target mod's factions have --------------------------------------------
    //
    // Legacy of Arkgneisis scores its faction's markets from hasIndustry(heavyindustry / orbitalworks); the AoTD sweep predicted those
    // checks fail when AoTD converts the industries (docs/AOTD_SWEEP_2026-10-12.md). One INFO line per market of each of the mod's own
    // factions: size, industries, whether the two heavy-industry ids exist, and the fleet quality and fleet size modifiers markets
    // feed fleet generation. API (javap RC8 starfarer.api.jar, 2026-10-11): MarketAPI.getStats().getDynamic().getMod(String)
    // (StatBonus.computeEffective(float)), Stats.FLEET_QUALITY_MOD / COMBAT_FLEET_SIZE_MULT, MarketAPI.hasIndustry/getIndustries.

    private void checkFactionEconomy() {
        for (String factionId : config.factions) {
            if (VANILLA_FACTIONS.contains(factionId)) {
                continue;
            }
            for (MarketAPI market : Global.getSector().getEconomy().getMarketsCopy()) {
                if (!factionId.equals(market.getFactionId())) {
                    continue;
                }
                StringBuilder industries = new StringBuilder();
                for (com.fs.starfarer.api.campaign.econ.Industry industry : market.getIndustries()) {
                    industries.append(industry.getId()).append(industry.isFunctional() ? "" : "(down)").append(' ');
                }
                float quality = market.getStats().getDynamic().getMod(com.fs.starfarer.api.impl.campaign.ids.Stats.FLEET_QUALITY_MOD).computeEffective(0f);
                float size = market.getStats().getDynamic().getMod(com.fs.starfarer.api.impl.campaign.ids.Stats.COMBAT_FLEET_SIZE_MULT).computeEffective(0f);
                ProbeLog.emit("faction-economy", ProbeLog.STATUS_INFO, factionId + "/" + market.getId(),
                        "size=" + market.getSize() + " heavyindustry=" + market.hasIndustry("heavyindustry") + " orbitalworks="
                                + market.hasIndustry("orbitalworks") + " fleetQualityMod=" + quality + " combatFleetSizeMult=" + size
                                + " industries: " + industries.toString().trim());
            }
        }
    }

    /** Why an expected industry supplies nothing: per market running it, whether it is functional, what it supplies and the
     *  market's conditions (AoTD's monoculture plots on Eochu Bres supplied no DNEEP vegetables, GRP-DNEEP-SUPPLY-AOTD-20261011). */
    private static void diagnoseSupply(String industryId) {
        for (MarketAPI market : Global.getSector().getEconomy().getMarketsCopy()) {
            com.fs.starfarer.api.campaign.econ.Industry industry = market.getIndustry(industryId);
            if (industry == null) {
                continue;
            }
            StringBuilder supplies = new StringBuilder();
            for (com.fs.starfarer.api.campaign.econ.MutableCommodityQuantity q : industry.getAllSupply()) {
                supplies.append(q.getCommodityId()).append('=').append(q.getQuantity().getModifiedInt()).append(' ');
            }
            StringBuilder conditions = new StringBuilder();
            for (com.fs.starfarer.api.campaign.econ.MarketConditionAPI condition : market.getConditions()) {
                conditions.append(condition.getId()).append(' ');
            }
            StringBuilder industries = new StringBuilder();
            for (com.fs.starfarer.api.campaign.econ.Industry other : market.getIndustries()) {
                industries.append(other.getId()).append(' ');
            }
            ProbeLog.emit("market-supply-diag", ProbeLog.STATUS_INFO, market.getId() + "/" + industryId,
                    "functional=" + industry.isFunctional() + " building=" + industry.isBuilding() + " supplies: " + supplies.toString().trim()
                            + "; industries: " + industries.toString().trim() + "; conditions: " + conditions.toString().trim());
        }
    }

    /** Read through getAllSupply/getAllDemand: BaseIndustry.getSupply(id) adds an empty entry for an id it lacks. */
    private static int quantity(List<com.fs.starfarer.api.campaign.econ.MutableCommodityQuantity> all, String commodity) {
        if (all == null) {
            return 0;
        }
        for (com.fs.starfarer.api.campaign.econ.MutableCommodityQuantity q : all) {
            if (q != null && commodity.equals(q.getCommodityId()) && q.getQuantity() != null) {
                return q.getQuantity().getModifiedInt();
            }
        }
        return 0;
    }

    private static void increment(java.util.Map<String, Integer> map, String key, int by) {
        Integer current = map.get(key);
        map.put(key, current == null ? by : current + by);
    }

    private static int count(java.util.Map<String, Integer> map, String key) {
        Integer value = map.get(key);
        return value == null ? 0 : value;
    }

    private static int reportContent(String kind, String stage, String id, String problem) {
        ProbeExercised.asked(stage, id);
        if (problem == null) {
            ProbeExercised.answered(stage, id);
            return 0;
        }
        ProbeLog.emit("content-ids", ProbeLog.STATUS_FAIL, kind + ":" + id, problem);
        return 1;
    }

    private static String variantProblem(String variantId, boolean build) {
        try {
            if (!Global.getSettings().doesVariantExist(variantId)) {
                return "doesVariantExist=false";
            }
            if (build) {
                FleetMemberAPI member = Global.getFactory().createFleetMember(FleetMemberType.SHIP, variantId);
                if (member == null) {
                    return "createFleetMember(SHIP) returned null";
                }
                return fittedProblem(member.getVariant(), "", 0);
            }
            return null;
        } catch (Throwable t) {
            return t.getClass().getName() + ": " + t.getMessage();
        }
    }

    // Building a member does not prove every id it lists resolves: a live run showed a variant naming a
    // missing weapon is a hard new-game fatal, but other ids may be carried or dropped quietly. Look each
    // one up directly (javap, RC8 starfarer.api.jar, 2026-09-27: ShipVariantAPI.getHullMods/
    // getFittedWeaponSlots/getWeaponId/getWings/getModuleSlots/getModuleVariant; SettingsAPI.getHullModSpec/
    // getWeaponSpec). A lookup that throws counts as missing. Modules are checked to a depth of 3.
    private static String fittedProblem(ShipVariantAPI variant, String where, int depth) {
        if (variant == null) {
            return where.isEmpty() ? "built member has no variant" : where + "no variant";
        }
        for (String modId : variant.getHullMods()) {
            if (!resolves("hullmod", modId)) {
                return where + "hull mod [" + modId + "] has no spec";
            }
        }
        for (String slot : variant.getFittedWeaponSlots()) {
            String weaponId = variant.getWeaponId(slot);
            if (weaponId != null && !resolves("weapon", weaponId)) {
                return where + "weapon [" + weaponId + "] in slot " + slot + " has no spec";
            }
        }
        for (String wingId : variant.getWings()) {
            if (wingId != null && wingProblem(wingId) != null) {
                return where + "wing [" + wingId + "] has no spec";
            }
        }
        if (depth < 3) {
            for (String slot : variant.getModuleSlots()) {
                String problem = fittedProblem(variant.getModuleVariant(slot), where + "module " + slot + ": ", depth + 1);
                if (problem != null) {
                    return problem;
                }
            }
        }
        return null;
    }

    // PRB-FIGHTER-01 (live run PRB-1b, 2026-09-13): a variant built as a SHIP came out as a vanilla Nebula,
    // because the game substitutes a default hull. Compare the built member's hull with the hullId the
    // .variant names (FleetMemberAPI.getHullId(), ShipHullSpecAPI.getBaseHullId(); javap 2026-09-27).
    private static String hullProblem(String variantId, String expectedHull) {
        if (expectedHull == null) {
            return null;
        }
        try {
            FleetMemberAPI member = Global.getFactory().createFleetMember(FleetMemberType.SHIP, variantId);
            String built = member.getHullId();
            String base = member.getHullSpec() == null ? null : member.getHullSpec().getBaseHullId();
            if (expectedHull.equals(built) || expectedHull.equals(base)) {
                return null;
            }
            return "built as hull [" + built + "] but the variant names [" + expectedHull + "] (substituted hull)";
        } catch (Throwable t) {
            return t.getClass().getName() + ": " + t.getMessage();
        }
    }

    private static boolean resolves(String kind, String id) {
        try {
            return "hullmod".equals(kind) ? Global.getSettings().getHullModSpec(id) != null : Global.getSettings().getWeaponSpec(id) != null;
        } catch (Throwable t) {
            return false;
        }
    }

    // P15 item 22.7: a special item works through its plugin class (Yunru's Unpack Blueprints). Build a
    // cargo stack of it in a throwaway cargo, which instantiates the plugin as real cargo does
    // (javap, RC8 starfarer.api.jar, 2026-09-27: SettingsAPI.getSpecialItemSpec, FactoryAPI.createCargo,
    // CargoAPI.addSpecial/getStacksCopy, CargoStackAPI.getPlugin).
    /** The item's plugin class is missing, refused by the sandbox or cannot be made. The game wraps all of these: ScriptStore throws
     *  RuntimeException("Problem loading class [..]") with the reason as its cause (javap of RC10, review of PR 408). */
    private static boolean pluginUnavailable(Throwable thrown) {
        for (Throwable t = thrown; t != null; t = t.getCause() == t ? null : t.getCause()) {
            if (t instanceof LinkageError || t instanceof ClassNotFoundException || t instanceof InstantiationException
                    || t instanceof IllegalAccessException || t instanceof SecurityException
                    || (t.getMessage() != null && t.getMessage().startsWith("Problem loading class"))) {
                return true;
            }
        }
        return false;
    }

    private static String specialItemProblem(String itemId) {
        boolean defined = false;
        try {
            if (Global.getSettings().getSpecialItemSpec(itemId) == null) {
                return "getSpecialItemSpec=null";
            }
            defined = true;
            CargoAPI cargo = Global.getFactory().createCargo(true);
            cargo.addSpecial(new SpecialItemData(itemId, null), 1);
            List<CargoStackAPI> stacks = cargo.getStacksCopy();
            if (stacks.isEmpty()) {
                return "addSpecial produced no cargo stack";
            }
            if (stacks.get(0).getPlugin() == null) {
                return "no plugin instance for the item";
            }
            return null;
        } catch (Throwable t) {
            if (defined && !pluginUnavailable(t)) {
                // 0.3.19: the item is made here without its data (a blueprint's wing, a rule's id), which its plugin may need:
                // four UNGP rule items and Tiandong's retrofit blueprint threw NullPointerException on 2026-12-26.
                ProbeLog.emit("content-ids", ProbeLog.STATUS_WARN, "item:" + itemId,
                        "its plugin threw without the item's data, which the probe does not know: " + t.getClass().getName() + ": " + t.getMessage());
                return null;
            }
            return t.getClass().getName() + ": " + t.getMessage();
        }
    }

    private static String wingProblem(String wingId) {
        try {
            return Global.getSettings().getFighterWingSpec(wingId) == null ? "getFighterWingSpec=null" : null;
        } catch (Throwable t) {
            return t.getClass().getName() + ": " + t.getMessage();
        }
    }

    // ---- custom planet/star spec lookups ---------------------------------------------

    // P15 item 25 (0.2.6). Zorg18 (2026-09-27): its artificial star, meant for Zorg Zeta, also appeared in random
    // systems through procgen weights. Every system the mod creates must exist; a mod body type with no procgen
    // weight must stay in those systems (FAIL otherwise), and one with a weight is reported with where it went.
    // API (javap, RC8 starfarer.api.jar, 2026-09-27): SectorAPI.getStarSystem(String)/getStarSystems(),
    // LocationAPI.getPlanets(), PlanetAPI.getTypeId(), StarSystemAPI.getBaseName().
    private static boolean nexerelinEnabled() {
        return Global.getSettings().getModManager().isModEnabled("nexerelin");
    }

    /** A random sector (Nexerelin's non-Corvus mode) has no vanilla Corvus system. Public API only: the script sandbox
     *  forbids reflection, so Nexerelin's SectorManager.getCorvusMode() cannot be called (0.2.10). */
    private static boolean nexerelinRandomSector() {
        return Global.getSector().getStarSystem("Corvus") == null;
    }

    /**
     * 0.2.22: SectorAPI.getStarSystem(String) did not return Nightcross's hidden abyssal system Nix although its save holds
     * "Nix Star System" (base name Nix, tags system_abyssal, theme_hidden; GRP7A-20261006), so fall back to scanning
     * getStarSystems() by base name, display name and id before calling a mod's system missing.
     */
    private static StarSystemAPI findSystem(String name) {
        StarSystemAPI direct = Global.getSector().getStarSystem(name);
        if (direct != null) {
            return direct;
        }
        for (StarSystemAPI system : Global.getSector().getStarSystems()) {
            if (name.equals(system.getBaseName()) || name.equals(system.getName()) || name.equals(system.getId())) {
                return system;
            }
        }
        return null;
    }

    private void checkCampaignLayout() {
        if (config.modSystems.isEmpty() && config.modBodyTypes.isEmpty()) {
            return;
        }
        int missing = 0;
        for (String name : config.modSystems) {
            if (findSystem(name) == null) {
                if (nexerelinRandomSector()) {
                    // 0.2.10: in Nexerelin's random sector a mod may skip its own systems by design (Exigency skips
                    // Tasserus unless SectorManager.getCorvusMode(), EXI-SOLO 2026-09-28).
                    ProbeLog.emit("campaign-layout", ProbeLog.STATUS_WARN, "system:" + name, nexerelinEnabled()
                            ? "not in the sector; Nexerelin random-sector mode, where mods may skip their systems"
                            : "not in the sector, which has no Corvus: another mod replaced the vanilla sector, and this one may not add its systems to it");
                } else {
                    ProbeLog.emit("campaign-layout", ProbeLog.STATUS_FAIL, "system:" + name, "the mod creates this system but it is not in the sector");
                    missing++;
                }
            }
        }
        Set<String> own = new HashSet<String>(config.modSystems);
        java.util.Map<String, List<String>> elsewhere = new java.util.LinkedHashMap<String, List<String>>();
        java.util.Map<String, Integer> total = new java.util.LinkedHashMap<String, Integer>();
        for (StarSystemAPI system : Global.getSector().getStarSystems()) {
            for (PlanetAPI planet : system.getPlanets()) {
                String type = planet.getTypeId();
                if (type == null || !config.modBodyTypes.containsKey(type)) {
                    continue;
                }
                Integer count = total.get(type);
                total.put(type, count == null ? 1 : count + 1);
                if (!own.contains(system.getBaseName())) {
                    List<String> where = elsewhere.get(type);
                    if (where == null) {
                        where = new java.util.ArrayList<String>();
                        elsewhere.put(type, where);
                    }
                    if (!where.contains(system.getBaseName())) {
                        where.add(system.getBaseName());
                    }
                }
            }
        }
        int leaked = 0;
        for (String type : config.modBodyTypes.keySet()) {
            List<String> where = elsewhere.get(type);
            if (where == null || where.isEmpty() || own.isEmpty()) {
                continue;
            }
            float weight = config.modBodyTypes.get(type);
            String listed = where.size() > 8 ? where.subList(0, 8) + " ..." : where.toString();
            if (nexerelinRandomSector()) {
                // 0.2.15: a sector without Corvus is generated by the mod (Ironclads' SystemComposer) or by Nexerelin;
                // systems cannot be attributed, so this is information, not a leak (GRP10X-20261005).
                ProbeLog.emit("campaign-layout", ProbeLog.STATUS_INFO, "type:" + type,
                        "in " + where.size() + " system(s) of a sector without Corvus (generated by the mod or Nexerelin; not attributable): " + listed);
                continue;
            }
            if (weight <= 0 && config.modBodyTypesComposed.contains(type)) {
                // 0.3.19: Tyrador and Vacuum name systems in code, so their own systems were called leaks (RC10W-20261226-G25, G26).
                ProbeLog.emit("campaign-layout", ProbeLog.STATUS_WARN, "type:" + type,
                        "in " + where.size() + " system(s) with a name the mod may have put together in code (not attributable): " + listed);
                continue;
            }
            ProbeLog.emit("campaign-layout", weight > 0 ? ProbeLog.STATUS_WARN : ProbeLog.STATUS_FAIL, "type:" + type,
                    "in " + where.size() + " system(s) the mod did not create" + (weight > 0 ? " (procgen weight " + weight + ")" : " (no procgen weight: should not happen)") + ": " + listed);
            if (weight <= 0) {
                leaked++;
            }
        }
        ProbeLog.emit("campaign-layout", missing + leaked == 0 ? ProbeLog.STATUS_OK : ProbeLog.STATUS_FAIL, "mod-systems",
                "systems expected=" + config.modSystems.size() + " missing=" + missing + "; mod body types=" + config.modBodyTypes.size()
                        + " counts=" + total);
    }

    private void checkPlanetSpecs() {
        // Planet types are keyed by PlanetSpecAPI.getPlanetType() and listed by getAllPlanetSpecs().
        // SettingsAPI.getSpec(PlanetSpecAPI.class, typeId, ...) never resolves them: it reported all
        // 1,010 vanilla planets as FAIL on the first working live run (PRB-PLANET-01).
        Set<String> knownTypes = new HashSet<String>();
        for (PlanetSpecAPI spec : Global.getSettings().getAllPlanetSpecs()) {
            if (spec != null && spec.getPlanetType() != null) {
                knownTypes.add(spec.getPlanetType());
            }
        }
        int checked = 0;
        int unresolved = 0;
        for (StarSystemAPI system : Global.getSector().getStarSystems()) {
            for (PlanetAPI planet : system.getPlanets()) {
                checked++;
                String typeId = planet.getTypeId();
                if (planet.getSpec() == null || typeId == null || !knownTypes.contains(typeId)) {
                    unresolved++;
                    ProbeLog.emit("planet-specs", ProbeLog.STATUS_FAIL, system.getBaseName() + "/" + planet.getId(),
                            "planet type [" + typeId + "] has no planet spec (getSpec()=" + (planet.getSpec() == null ? "null" : "set") + ")");
                }
            }
        }
        ProbeLog.emit("planet-specs", unresolved == 0 ? ProbeLog.STATUS_OK : ProbeLog.STATUS_FAIL, "all-systems",
                "planets checked=" + checked + " unresolved=" + unresolved + " known types=" + knownTypes.size());
    }
}
