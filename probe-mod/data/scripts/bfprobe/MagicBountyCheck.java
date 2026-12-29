package data.scripts.bfprobe;

import com.bridgeforge.probe.BountyCheck;
import com.bridgeforge.probe.ProbeLog;
import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.campaign.CampaignFleetAPI;
import com.fs.starfarer.api.fleet.FleetMemberAPI;
import java.util.Iterator;
import java.util.List;
import org.magiclib.bounty.ActiveBounty;
import org.magiclib.bounty.MagicBountyCoordinator;
import org.magiclib.bounty.MagicBountyLoader;
import org.magiclib.bounty.MagicBountySpec;

/**
 * Probe 0.3.2, loose script compiled by the game (Janino) only when MagicLib is enabled; loaded by BountyProbe. Logs
 * BF-PROBE|ver|bounty|OK|mod/id|faction=.. flagship=.. presets=n/expected members=n fp=n minFp=n, FAIL when no fleet is
 * created, the faction differs from the spec, the fleet's flagship is not the one the spec names, or preset ships are missing. No generics: Janino compiles this file.
 * API (javap, MagicLib 1.5.7, 2026-10-22): MagicBountyLoader.getBountyData(String); MagicBountyCoordinator.getInstance(),
 * createActiveBounty(String, MagicBountySpec), resetBounty(String); ActiveBounty.getFleet(), getPresetShipsInFleet();
 * MagicBountySpec fields fleet_faction, fleet_flagship_variant, fleet_preset_ships, fleet_min_FP.
 */
public class MagicBountyCheck implements BountyCheck {

    public void check(String modId, String bountyId) {
        String subject = modId + "/" + bountyId;
        MagicBountySpec spec = MagicBountyLoader.getBountyData(bountyId);
        if (spec == null) {
            ProbeLog.emit("bounty", ProbeLog.STATUS_FAIL, subject, "MagicLib has no bounty data for this id (not loaded)");
            return;
        }
        int expectedPresets = 0;
        if (spec.fleet_preset_ships != null) {
            Iterator counts = spec.fleet_preset_ships.values().iterator();
            while (counts.hasNext()) {
                Object count = counts.next();
                if (count instanceof Integer) {
                    expectedPresets += ((Integer) count).intValue();
                }
            }
        }
        MagicBountyCoordinator coordinator = MagicBountyCoordinator.getInstance();
        ActiveBounty active = coordinator.createActiveBounty(bountyId, spec);
        CampaignFleetAPI fleet = active == null ? null : active.getFleet();
        if (fleet == null) {
            ProbeLog.emit("bounty", ProbeLog.STATUS_FAIL, subject, "createActiveBounty returned no fleet (faction=" + spec.fleet_faction + ")");
            coordinator.resetBounty(bountyId);
            return;
        }
        List presets = active.getPresetShipsInFleet();
        FleetMemberAPI flagship = fleet.getFlagship();
        String flagshipId = flagship == null || flagship.getVariant() == null ? "none" : flagship.getVariant().getHullVariantId();
        String fleetFaction = fleet.getFaction() == null ? "none" : fleet.getFaction().getId();
        boolean factionOk = spec.fleet_faction == null || spec.fleet_faction.length() == 0 || spec.fleet_faction.equals(fleetFaction);
        // MagicFleetBuilder (MagicLib 1.6.3 source) only logs a warning for a flagship it cannot make, fills the fleet and makes
        // another ship the flagship, so "there is a flagship" proves nothing. The flagship is in the preset list too: a spec that
        // names one and N other ships gives N+1, and N means that one ship is missing. All 57 results in the logs of 2026-12-29 do.
        boolean named = spec.fleet_flagship_variant != null && spec.fleet_flagship_variant.length() > 0;
        boolean flagshipOk = !named || isFlagship(flagship, flagshipId, spec.fleet_flagship_variant);
        int present = presets == null ? 0 : presets.size();
        boolean presetsOk = present >= expectedPresets + (named ? 1 : 0);
        String detail = "faction=" + fleetFaction + " flagship=" + flagshipId
                + " presets=" + present + "/" + expectedPresets
                + " members=" + fleet.getFleetData().getNumMembers() + " fp=" + fleet.getFleetPoints() + " minFp=" + spec.fleet_min_FP;
        String status = factionOk && flagshipOk && presetsOk ? ProbeLog.STATUS_OK : ProbeLog.STATUS_FAIL;
        String prefix = !factionOk ? "faction " + fleetFaction + " expected " + spec.fleet_faction + "; "
                : !flagshipOk ? "flagship " + spec.fleet_flagship_variant + " missing; "
                : !presetsOk ? (expectedPresets + (named ? 1 : 0) - present) + " preset ship(s) missing (the flagship counts as one); " : "";
        ProbeLog.emit("bounty", status, subject, prefix + detail);
        fleet.despawn();
        coordinator.resetBounty(bountyId);
    }

    /** The named variant, or a ship of its hull: an autofit may give the variant another id. */
    private static boolean isFlagship(FleetMemberAPI flagship, String flagshipId, String named) {
        if (flagship == null) {
            return false;
        }
        return named.equals(flagshipId) || (Global.getSettings().doesVariantExist(named)
                && Global.getSettings().getVariant(named).getHullSpec().getHullId().equals(flagship.getHullId()));
    }
}
