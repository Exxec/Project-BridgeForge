"""The short names the game writes into a save, in one table (ROADMAP-3 106.3, S1, S4, S6, S10), and those a mod registers.

XStream writes a registered alias instead of a class name, and a registered attribute alias instead of a field name. The game
registers 613 class aliases and 1,211 attribute aliases in two places, `com.fs.starfarer.campaign.save.CampaignGameManager` and
`com.fs.starfarer.api.impl.campaign.CoreLifecyclePluginImpl.configureXStream` (javap of 0.98.5a-RC10, RC9, RC7 and 0.98a-RC8, 2026-12-29;
the four sets are the same; RC8-101). No other class of the core calls `XStream.alias`.
"""
from __future__ import annotations

import struct
import zipfile
from pathlib import Path

# Every name the game registers with XStream.alias. In a save such a name is the game's own class, also when a mod has a class
# with the same simple name (`data.scripts.Market` is written in full unless its plugin registers an alias).
GAME_ALIASES = frozenset("""
    ADat AI AMdl AbandonedStation AbilitySlot AbilitySlots AbilityUseData AccidentContext AccidentManager ActionIndicator AddedStream AdminData
    AggregateBountyData AnalyzeEntityIntelCreator AnalyzeEntityMissionIntel Animation AptitudeLevel AssignmentModulePlugin AsteroidBeltParams
    AsteroidBeltTerrainPlugin AsteroidFieldParams AsteroidFieldTerrainPlugin AsteroidImpact Astrd AuroraRenderer AvailableOfficer BBox
    BEI-EventStageData BHM-DefeatTriggerAdded BHM-ImportanceData BHM-MakeNonStoryCriticalAction BHM-SetFleetFlagAction BHM-StageData BHM-VS
    BackgroundAndStars BarEventManager BaseAnimation BaseAssignmentAI BaseBountyData BaseCampaignEntity BaseCustomBounty BaseCustomEntityPlugin
    BaseEventIntel BaseEventPlugin BaseGenericPlugin BaseHazardCondition BaseHubMission BaseHubMissionCreator BaseIntelPlugin BaseLocation
    BaseMarketConditionPlugin BaseMissionHub BaseMissionIntel BaseRingTerrain BaseRouteFleetManager BaseSubmarketPlugin BaseTerrain Battle
    BlackMarketPlugin BlendMode BlueprintSpecialData BreadcrumbIntel BreadcrumbIntelV2 BreadcrumbSpecialData BuffManager CABTState CCEnt CESState
    CIStack COMkt COrbt COrbtPD COrbtWS CQD CREvent CRLPSBuff CRRecoveryBuff CShiftData CShiftData2 CaEnLa CampaignClock CampaignEngine
    CampaignEventManager CampaignEventTarget CampaignFleetAI CampaignFleetMemberView CampaignFleetView CampaignFloatingText CampaignHelpManager
    CampaignOrbitalStation CampaignPingSpec CampaignShipEngineGlow CampaignTerrain CampaignTutorialScript CampaignTutorialStage CargoAPI CargoData
    CargoItemType CargoManifestSpecialData CargoPodsEntityPlugin CargoPodsIntel CargoPodsResponse CellStateTracker CharacterStats CircularFleetOrbit
    CircularOrbitWithSpin Classifier CollectionItemView CollectionView CollectionViewDelegate ColorShifter ColorShifter2 CombatTaskType
    CombatViewport CommDirectory CommDirectoryEntry CommMessage CommRelayEP CommSnifferIntel CommodityData CommodityStats ConPt ContactIntel
    Contrail ContrailEngine ContrailWidthMode CoreBuildObjectiveTypePicker CoreCampaignPluginImpl CoreDiscoverEntityPlugin
    CoreEventProbabilityManager CoreScript CoronaParams CoronalTapParticleScript CorruptPLClerkSuppliesBarEvent
    CorruptPLClerkSuppliesBarEventCreator CottageIndustry CrewComposition Cryorevival Cryosanctum CryosleeperEntityPlugin CryosleeperIntel DDOv
    DFInfl DFInflP DGRow DNO DebrisFieldParams DebrisFieldTerrainPlugin DecivIntel DecivTracker Decivilized DelayedActionScript
    DelayedFleetEncounter DeliveryBarEvent DeliveryBarEventCreator DeliveryFailureConsequences DeliveryMissionIntel DemandValueTracker
    DerSpecialType DerelictShipData DerelictShipEntityPlugin DiktatLobsterBarEvent DiktatLobsterBarEventCreator DisposableAggroAssignmentAI
    DisposableFleetManager DisposableHostileActivityFleetManager DisposableLuddicPathFleetManager DisposablePirateFleetManager Dissident
    DistressCallAbility DistressCallIntel DistressCallNormalAssignmentAI DistressCallOutcome DistressCallPirateAmbushAssignmentAI
    DistressCallPirateAmbushTrapAssignmentAI DistressCallResponseAssignmentAI DistressCallResponsePirateAssignmentAI DistressResponseData
    DomainSurveyDerelictSpecial DomainSurveyDerelictSpecialData DonationOfferCreator DrDat DynamicParticleGroup DynamicRing DynamicStats EB EC ERDat
    ESlotData EconWorkParams Economy EconomyFleetAssignmentAI EconomyFleetRouteManager EmB EmBAI EnabledModData EncounterManager EventHorizonPlugin
    EventProbability ExSalv FADat FCI-RepChangeData FDNode FJA FMRelation FMStatus FMmbr FParams FUtil Faction FactionCommissionIntel
    FactionHostilityEvent FactionHostilityIntel FactionHostilityManager FactionHostilityPairKey FactionTradeRepData Fader Fader.State Farming
    FastIterationClassifier FieldRepairsScript FighterBlueprintOfferCreator FighterWingFormation FighterWingSpec Flare FlareManager FleetData
    FleetMemberPick FleetMemberStatus FleetMemberType FlickerUtil Flt FoodShortage FoodShortageEvent FormationType FreeMarket Frontier
    FuelProduction FullName GAAtTheGates GATransverseJump GLListToken GSDat GSPing GScan GalatiaMarketScript GalatianAcademyStipend GateData
    GateEntityPlugin GateIntel Gender GenericMissionManager GenericPluginManager GenericTextureParticle GoDA GoDAAI GroundDefenses
    HasslePlayerScript Headquarters HeavyIndustry HegemonyInspectionManager HelpDialogStatus HistorianBarEvent HistorianBarEventCreator
    HistorianData HostileActivityEventIntel HubMissionBarEventWrapper HubMissionWithTriggers HullSize HullVariantSpec Hydroponics HyperStormBoost
    HypershuntIntel Hyperspace HyperspaceTerrainPlugin HyperspaceTopographyEventIntel IDt IPReactionScript ITracker IUtil ImportantPeople InPA
    InPAAI InteractionDialogImageVisual InvestigationEventGoodRepWithOther InvestigationEventSmugglingV2 JDst JP.CoronaData JP.RingData
    JumpDestination JumpPlan JumpPoint LMod LargeRefugeePopulation LayeredRenderable LayeredRenderer LightIndustry LionsGuardHQ
    LocalResourcesSubmarketPlugin LocationToken Lp LuddicCraftBarEvent LuddicCraftBarEventCreator LuddicFarmerBarEvent LuddicFarmerBarEventCreator
    LuddicMajority LuddicPathBaseBarEvent LuddicPathBaseIntel LuddicPathBaseManager LuddicPathCells LuddicPathCellsIntel LuddicShrineIntel MCQ MCon
    MExp MFAI MPFD MReq MS.StatMod MStat MStatWTM MagneticFieldParams MagneticFieldTerrainPlugin ManagedFleetData MapFilterData Market
    MarketDecivData MarketDemand MarketDemandData MaxBurnBuff Memory MercAssignmentAIV2 MercFleetManagerV2 MercsOnTheRunBarEvent
    MercsOnTheRunBarEventCreator MessageClickAction MessagePara MessageSection MilRespP MilRespScr MilitaryBase MilitarySubmarketPlugin Mining
    MiscFleetRouteManager MissionAvailability MissionBoard MissionCompletionRep MissionFleetAutoDespawn MissionResult MissionTrigger
    ModAndPluginData ModDependency ModularFleetAIAPI MonthlyReport MonthlyReportNodeTooltipCreator MultiFrameTask MutableValue NESpawnData NGW NMdl
    NTP NavBuoyEP NavigationModulePlugin NearbyEventsEvent NoFuelDriftScript OSGRec ObjectRepository OfficerData OfficerManagerEvent
    OpenMarketPlugin OptionalFleetData OrbitalBurns OrbitalStation OrganizedCrime Outpost PCMarket PKDefenderPluginImpl PLStatCargo PLStatColonies
    PLStatCredits PLStatCrew PLStatFleet PLStatFuel PLStatLevel PLStatMarines PLStatSupplies PLTextEntry PPBuff PSDiff PTDFS Pair ParticleController
    PatrolAssignmentAI PatrolAssignmentAIV4 PatrolFleetData PatrolFleetManager PatrolFleetManagerV2 PeakPerformanceBuff PerShipData Person
    PersonBountyIntel PersonBountyManager PersonData PersonImportance PersonLocation PersonalFleetHoracioCaden PersonalFleetOxanaHyder
    PirateActivity PirateActivityIntel PirateBaseIntel PirateBaseManager PirateBaseRumorBarEvent PlanetSpec PlanetaryShield
    PlanetaryShieldBarEventCreator PlayerCharacterData PlayerFleetPersonnelTracker PlayerRelatedPirateBaseManager PlayerTradeDataForSubmarket
    PlayerTradeProfitabilityData PlaythroughLog Plnt Population PopulationAndInfrastructure PortsideBarData PriceCalculator PriceUpdate
    ProcgenUsedNames ProcurementMissionCreator ProcurementMissionIntel ProductionReportIntel PulsarBeamTerrainPlugin PunExData
    PunitiveExpeditionManager QuartermasterCargoSwapBarEvent QuartermasterCargoSwapBarEventCreator RAT RFICGen RSA RSICGen RSprite
    RadioChatterParams RadioChatterTerrainPlugin RaidIntel Random ReachEconomy RecentUnrest RecentUnrestEvent Refining RegionalCapital Relationship
    RelationshipTarget RemnantAssignmentAI RemnantNexusIntel RemnantSeededFleetManager RemnantStationFleetManager RepTrackerEvent
    ReputationChangeData ResourceDepositsMC RingBand RingParams RingSystemTerrainPlugin RogueMinerMiscFleetManager RouteData RouteFleetAssignmentAI
    RouteFleetSpawner RouteManager RtSeg RuinsFleetRouteManager RuralPolity SBonus SCEPlugin SCInd SDSpecialType SFMdl SLvl SMMdl SModRec SSeg
    SalvageDefenderModificationPluginImpl SalvorsTallyIntel SaveGameData SaveNagScript SavedHintData SavedVariantData ScA ScavengerFleetAssignmentAI
    ScientistAICoreBarEvent ScientistAICoreBarEventCreator ScientistAICoreIntel SeBA SeBAAI SeededFleet SeededFleetManager SensorArrayEP
    SensorContactIndicator SensorContactIndicatorManager SharedData ShipBlueprintOfferCreator ShipCondition ShipQuality ShipRecoverySpecialData
    ShipSalesData ShipStatus ShipbreakingCenter ShippingDisruption SimUpdateIntel SleeperPodsSpecialData SleeperSpecialType SlipParams SlipTP2
    SlipstreamManager-StreamData SmoothMovementModule[] Smuggling SmugglingScanScript SourceBasedFleetManager SpID Spaceport SpecBarEventCreator
    SpecialItemOfferCreator Sprite Sstm StageConnection StarCoronaAkaMainyuTerrainPlugin StarCoronaTerrainPlugin StealthMinefields StoragePlugin
    StrategicModule StrategicModulePlugin SuBA SuBAAI Submarket SurveyDataSpecialData SurveyPlanetIntelCreator SurveyPlanetMissionIntel SystemBounty
    SystemBountyIntel SystemBountyManager TI TTr TacticalModule TacticalModulePlugin TechMining TemporaryStatMod TimeoutTracker
    TopographicDataSpecialData TowCable TowCableBuff TrA TrAI TradeCenter TradeCenter2 TradeDisruption TradeFleetDepartureIntel TradeInfoUpdateEvent
    TransactionLineItem TransmitterTrapSpecialData TriTachLoanBarEvent TriTachLoanBarEventCreator TriTachLoanIncentiveScript
    TriTachMajorLoanBarEvent TriTachMajorLoanBarEventCreator TriggerFleetAssignmentAI TutorialLeashAssignmentAI TutorialMissionIntel
    TutorialMissionStage UFHLOrbt UFSLOrbt UpdateFromHyperspaceLocation UpdateFromSystemLocationOrbit UrbanizedPolity VShiftData VShiftData2
    ValueHistory ValueShifter ValueShifter2 VarArray VarRes VarSet VariantSource ViceDemand WGSpec WRPck WSR.V WTMTSM WarSimScript
    WarningBeaconEntityPlugin WarningBeaconIntel WarpingSpriteRenderer Waystation WeaponBlueprintOffer WeaponBlueprintOfferCreator WeaponGroupType
    WorldArid WorldBarrenMarginal WorldDesert WorldIce WorldJungle WorldTerran WorldTundra WorldTwilight WorldUninhabitable WorldWater WormholeIntel
    ZigFIDConfig ZigLeashAssignmentAI bp com.fs.starfarer.campaign.fleet.RepairTracker$CREvent e f-a fp i-a ip l-h-m oR st v2f
""".split())

# The short names XStream itself registers (javap of `XStream.setupAliases` in RC10's xstream-1.4.10.jar, 2027-01-01) and the one its
# DynamicProxyMapper writes: in a class attribute they need no provider.
XSTREAM_NAMES = frozenset("""
    activation-data-flavor auth-subject awt-color awt-font awt-text-attribute big-decimal big-int bit-set boolean byte char charset chrono-field
    chrono-unit chronology concurrent-hash-map constructor currency date day-of-week double duration dynamic-proxy empty-list empty-map empty-set
    entry enum-map enum-set field file fixed-clock float gregorian-calendar hashtable hijrah-date hijrah-era instant int iso-field iso-unit
    japanese-date japanese-era java-class julian-field linked-hash-map linked-hash-set linked-list list local-date local-date-time local-time
    locale long map method minguo-date minguo-era month month-day null number object offset-clock offset-date-time offset-time path period
    properties serialized-lambda set short singleton-list singleton-map singleton-set sorted-set sql-date sql-time sql-timestamp string
    string-buffer string-builder system-clock temporal-value-range thai-buddhist-date thai-buddhist-era tick-clock trace tree-map tree-set uri
    url uuid vector week-fields xml-duration year year-month zone-id zoned-date-time
""".split())

# The attributes that hold a class name: `class` is written `cl` (aliasSystemAttribute); `defined-in` (AbstractReflectionConverter, a
# field two classes of one hierarchy declare), `enum-type` (EnumSetConverter, EnumMapConverter) and `resolves-to` keep their names, and
# XStream calls mapper.realClass on each (javap of RC10's xstream-1.4.10.jar, 2026-12-29; RC8-102).
CLASS_ATTRIBUTES = ("cl", "class", "defined-in", "enum-type", "resolves-to")

# Lists of scripts and listeners: BaseLocation.scripts is saved as `scr`, BaseCampaignEntity.scripts as `sc`; the sector's own
# fields keep their names.
SCRIPT_CONTAINERS = frozenset({"scripts", "scr", "sc", "listeners", "listenersWithTimeout"})


def holds_scripts(path: tuple[str, ...]) -> bool:
    """Whether the last element of `path` stands in a list of scripts or listeners. The listeners of the sector's ListenerManager stand in
    `listenerManager/listeners/saved`; every location keeps its entities in a list of the name `saved` too (rig saves, 2026-12-31)."""
    return len(path) >= 2 and (path[-2] in SCRIPT_CONTAINERS or path[-2] == "saved" and path[-4:-2] == ("listenerManager", "listeners"))

# Names of packages that belong to the game or to Java, never to a mod.
GAME_PACKAGES = ("java.", "javax.", "com.fs.", "org.lwjgl.", "org.json.", "org.apache.log4j.", "com.thoughtworks.xstream.")
_JAVA_KEYWORDS = frozenset(
    "abstract assert boolean break byte case catch char class const continue default do double else enum extends final "
    "finally float for goto if implements import instanceof int interface long native new null package private "
    "protected public return short static strictfp super switch synchronized this throw throws transient try void "
    "volatile while".split())


def is_obfuscated_name(token: str) -> bool:
    """`if.new`, `super.Object`: the game's obfuscator names packages, classes and fields with Java keywords, a mod cannot."""
    return token.split(".", 1)[0] in _JAVA_KEYWORDS


_Constant = tuple[str, str]  # ("S", a string), ("C", an internal class name) or ("?", "")
_FALSE_TRUE = (3, 4)  # iconst_0, iconst_1


class PluginAliases:
    """What a mod's plugin registers with XStream: `paired` is alias -> class (dotted, `$` for an inner class); `unpaired` holds
    names it loads in that code whose class could not be read beside them (an array, a loop). `twice` holds paired names it also
    registers for another class: which of the two the game ends up with depends on the order the code runs in. `unread` says why it may
    register names that could not be read (a name or class worked out while the game runs, code of another mod); empty when it does not."""

    __slots__ = ("paired", "twice", "unpaired", "unread")

    def __init__(self, paired: dict[str, str] | None = None, unpaired: set[str] | None = None) -> None:
        self.paired, self.unpaired = paired or {}, unpaired or set()
        self.twice: set[str] = set()
        self.unread = ""

    def pair(self, name: str, target: str) -> None:
        if self.paired.get(name, target) != target:
            self.twice.add(name)
        self.paired[name] = target


def _class_by_name(descriptor: str, before: list[tuple[int, _Constant]]) -> int | None:
    """For a call of `Class.forName`, how far from the top of the stack its name is; None when the name is not a text loaded right
    before the call. A field, a parameter or a text put together leaves nothing here, and the text below would be another one."""
    from bridgeforge.atlas.atlas_classfile import _ALOAD

    if descriptor.startswith("(Ljava/lang/String;)"):
        return 1 if before and before[-1][1][0] == "S" else None
    plain = len(before) >= 3 and before[-1][0] == _ALOAD and before[-2][0] in _FALSE_TRUE and before[-3][1][0] == "S"
    return 2 if plain else None


_XSTREAM = "com/thoughtworks/xstream/XStream"
_INVOKEDYNAMIC = 0xba
_GAME_CODE = ("com/fs/", "com/thoughtworks/", "java/")
_MAX_METHODS = 2_000
_TAKES_NAME_AND_CLASS = "Ljava/lang/String;Ljava/lang/Class;"


def _methods(entries: dict[str, Path], owner: str) -> tuple[list, str]:
    """(the method bodies of one of the mod's classes, its superclass), or nothing when it cannot be read."""
    from bridgeforge.atlas.atlas_classfile import ClassFormatError, iter_method_code, parse_class
    from bridgeforge.zipsafe import read_class

    jar = entries.get(owner + ".class")
    if jar is None:
        return [], ""
    try:
        with zipfile.ZipFile(jar) as archive:
            data = read_class(archive, owner + ".class")
        return (list(iter_method_code(data)), parse_class(data).super_name or "") if data else ([], "")
    except (OSError, zipfile.BadZipFile, KeyError, ClassFormatError):
        # The game cannot load a damaged class either, so it registers no name. A damaged jar was refused when it was indexed.
        return [], ""


def _read_method(code: bytes, pool, aliases: PluginAliases, entries: dict[str, Path]) -> list[tuple[str, str]]:
    """Adds the aliases one method registers; returns the mod's own (class, method) it hands the XStream object to."""
    from bridgeforge.atlas.atlas_classfile import _ALOAD, _ASTORE, _INVOKES, _LDC, _LDC_W, instructions

    pushed: list[_Constant] = []
    local: dict[int | None, _Constant] = {}
    calls = []
    before: list[tuple[int, _Constant]] = []  # the last instructions, each with the constant it loaded
    for pc, op, arg in instructions(code):
        depth = len(pushed)
        if op in (_LDC, _LDC_W):
            text, name = pool.string(arg), pool.class_name(arg)
            pushed.append(("S", text) if text is not None else ("C", name) if name else ("?", ""))
        elif op == _ASTORE and pushed:
            local[arg] = kept = pushed.pop()  # Kotlin keeps the class in a local first
            aliases.unpaired |= {kept[1]} if kept[0] == "S" else set()
        elif op == _ALOAD:
            pushed.append(local.get(arg, ("?", "")))
        elif op in _INVOKES:
            owner, name, descriptor = pool.member(arg)
            strings = [i for i, (kind, _value) in enumerate(pushed) if kind == "S"]
            at = strings[-1] if strings else -1
            by_name = _class_by_name(descriptor, before) if (owner, name) == ("java/lang/Class", "forName") else None
            if by_name is not None:  # as the plugin `gene rename-class` generates
                pushed[-by_name:] = [("C", pushed[-by_name][1].replace(".", "/"))]
                before = []
                continue
            registers = owner != _XSTREAM or name in ("alias", "aliasType")  # useAttributeFor takes a name and a class too
            if registers and _TAKES_NAME_AND_CLASS in descriptor and at >= 0 and at + 1 < len(pushed) and pushed[at + 1][0] == "C":
                aliases.pair(pushed[at][1], pushed[at + 1][1].replace("/", "."))
                # A table of names and classes registered in a loop: only its last pair stands beside the call.
                aliases.unpaired |= {value for kind, value in (*pushed[:at], *pushed[at + 2:]) if kind == "S"}
            elif owner == _XSTREAM and name in ("alias", "aliasType", "aliasPackage"):
                aliases.unread = f"its plugin registers names with {name}() that are worked out while the game runs"
                aliases.unpaired |= {value for kind, value in pushed if kind == "S"}
            elif owner != _XSTREAM or name not in ("aliasAttribute", "aliasField", "omitField", "useAttributeFor", "addImplicitCollection"):
                aliases.unpaired |= {value for kind, value in pushed if kind == "S"}
            if _XSTREAM in descriptor and owner + ".class" in entries:
                calls.append((owner, name))
            elif _XSTREAM in descriptor and owner != _XSTREAM and not owner.startswith(_GAME_CODE):
                aliases.unread = f"its plugin hands the registering of names to {owner.replace('/', '.')}, a class of another mod"
            pushed = []
        elif op == _INVOKEDYNAMIC and _XSTREAM in pool.text(pool.entries[pool.entries[struct.unpack_from(">H", code, pc + 1)[0]][2]][2]):
            aliases.unread = "its plugin registers names in a lambda, which is not read"
        before = [*before[-2:], (op, pushed[-1] if len(pushed) > depth else ("?", ""))]
    aliases.unpaired |= {value for kind, value in pushed if kind == "S"}
    return calls


def plugin_aliases(plugin: str, entries: dict[str, Path]) -> PluginAliases:
    """The aliases the class `plugin` (dotted) registers in configureXStream, and in every method of the mod it hands the XStream
    object to: Nexerelin does it in XStreamConfig, Roider Union in one method per class (javap 2026-12-29). A method the class does not
    have itself is its superclass's."""
    aliases = PluginAliases()
    queue = [(plugin.replace(".", "/"), "configureXStream")]
    seen: set[tuple[str, str]] = set()
    while queue and len(seen) < _MAX_METHODS:
        owner, wanted = target = queue.pop()
        if target in seen:
            continue
        seen.add(target)
        methods, above = _methods(entries, owner)
        if above and not any(name == wanted for _owner, name, *_rest in methods):
            queue.append((above, wanted))  # not written in this class: the one it inherits runs
            if above + ".class" not in entries and not above.startswith(_GAME_CODE):
                aliases.unread = f"its plugin inherits from {above.replace('/', '.')}, a class of another mod"
        for _owner, name, code, pool, _params in methods:
            if name != wanted:
                continue
            try:
                queue += _read_method(code, pool, aliases, entries)
            except (struct.error, IndexError, KeyError):  # truncated code: what was read before it stands
                continue
    aliases.unpaired -= set(aliases.paired) | GAME_ALIASES
    return aliases
