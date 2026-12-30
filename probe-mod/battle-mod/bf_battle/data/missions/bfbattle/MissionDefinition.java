package data.missions.bfbattle;

import com.fs.starfarer.api.fleet.FleetGoal;
import com.fs.starfarer.api.fleet.FleetMemberType;
import com.fs.starfarer.api.mission.FleetSide;
import com.fs.starfarer.api.mission.MissionDefinitionAPI;
import com.fs.starfarer.api.mission.MissionDefinitionPlugin;

import data.scripts.bfbattle.BfBattlePlugin;

/** One empty hull a side, because a mission needs them; the plugin puts the scenario's fleets on the field. Rig only. */
public class MissionDefinition implements MissionDefinitionPlugin {

    public void defineMission(MissionDefinitionAPI api) {
        api.initFleet(FleetSide.PLAYER, "BF", FleetGoal.ATTACK, false, 1);
        api.initFleet(FleetSide.ENEMY, "BF", FleetGoal.ATTACK, true, 1);
        api.setFleetTagline(FleetSide.PLAYER, "Bystander");
        api.setFleetTagline(FleetSide.ENEMY, "Bystander");
        api.addBriefingItem("BridgeForge battles: AI-controlled, ends by itself; results are BALANCE lines in the log");
        api.addToFleet(FleetSide.PLAYER, "kite_Hull", FleetMemberType.SHIP, "Bystander A", true);
        api.addToFleet(FleetSide.ENEMY, "kite_Hull", FleetMemberType.SHIP, "Bystander B", false);
        api.initMap(-9000f, 9000f, -9000f, 9000f);
        api.addPlugin(new BfBattlePlugin());
    }
}
