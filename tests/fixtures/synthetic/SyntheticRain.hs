<?xml version="1.0" encoding="UTF-8"?>
<HydrologicSampling Name="SyntheticRain" Type="Flow Frequency">
  <Version>2.0</Version>
  <HydroRate Modality="Annual" />
  <HydroSeasons>
    <HydroSeason SeasonShape="Uniform" Start="01Jan" End="31Dec" />
  </HydroSeasons>
  <SampledSeason>Annual</SampledSeason>
  <ProbabilitySeasonOne>1.0</ProbabilitySeasonOne>
  <SeasonHydroEvents>
    <SeasonHydroEvent>
      <SeasonName>Annual</SeasonName>
      <HydroEvents Method="Monte Carlo">
        <ArtLocationsPFF>
          <LocationPFF CompPtName="SYN-SYN N Inflow-Test" Parameter="Flow"
           Distribution="LogPearsonTypeIII" EqYearsRecord="50.0" RandomizeSkew="true">
            <ParticularProbabilities>
              <Entry Prob="0.001" />
              <Entry Prob="0.01" />
            </ParticularProbabilities>
            <distributions>
              <Days7 DurationGranul="Days" DurationValue="7">
                <distributionParameters LP3Mean="2.5" LP3Stdv="0.4" LP3Skew="0.1"
                 GEVLoctn="-3.4028234663852886E38" />
              </Days7>
            </distributions>
          </LocationPFF>
        </ArtLocationsPFF>
        <ShapeCollections>
          <FlowShapeCollection LocationEP="SYN-SYN N Inflow-Test">
            <ArtShapeSets>
              <ShapeSet Name="SyntheticShapes" FilterEPMin="0.0" FilterEPMax="1.0" Weight="1.0">
                <CompPtTable><Entry DSSFile="shared/synthetic-events.dss" /></CompPtTable>
              </ShapeSet>
            </ArtShapeSets>
          </FlowShapeCollection>
        </ShapeCollections>
      </HydroEvents>
    </SeasonHydroEvent>
  </SeasonHydroEvents>
  <StratificationSettings StratificationDist="EXPONENTIAL"
   StratificationLocTag="SYN-SYN N Inflow-Test" StratificationFirstBound="0.001"
   ApplyStratification="true" />
</HydrologicSampling>
