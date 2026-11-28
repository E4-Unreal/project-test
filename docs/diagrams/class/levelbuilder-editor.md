# LevelBuilderEditor 상세 (클래스)

```mermaid
---
title: LevelBuilderEditor 상세 (클래스)
---
classDiagram
  class UOpeningBlueprintBuilder {
    +LoadDescs(Path) bool
    +SetDescs(Descs)
    +Build() FLevelBuilderResult
    +GetBlueprintPath(Name) FString
    +GetResult() FLevelBuilderResult
    #ImportMeshes() bool
    #CreateBlueprint(Desc) UBlueprint
    #AddPartComponents(BP, Desc) bool
    #AddOpeningComponent(BP, Desc) bool
    #DeliverSpec(BP, Desc) int32
    -TArray~FOpeningBlueprintDesc~ Descs
    -FLevelBuilderResult Result
  }
  class ULevelBuilder {
    +LoadManifest(Path) bool
    +Build() FLevelBuilderResult
    +GetResult() FLevelBuilderResult
    #ImportMeshes() bool
    #BuildPackedSourceLevel() bool
    #CreatePackedBlueprint() bool
    #BuildOpeningBlueprints() bool
    #BuildSpaceLevel() bool
    -FLevelBuilderManifest Manifest
    -FLevelBuilderResult Result
  }
  class FLevelBuilderMeshImporter {
    +Import(Meshes, Root) TMap
  }
  class FLevelBuilderManifest {
    +int32 SchemaVersion
    +TArray~FLevelBuilderMeshDesc~ Meshes
    +TArray~FOpeningBlueprintDesc~ Blueprints
    +TArray~FLevelBuilderPlacement~ Packed
    +TArray~FLevelBuilderPlacement~ Loose
    +TArray~FLevelBuilderOpeningPlacement~ Openings
  }
  class FOpeningBlueprintDesc {
    +FName BlueprintName
    +ELevelBuilderOpeningKind Kind
    +TSoftClassPtr~AActor~ ParentClass
    +TSoftClassPtr~UActorComponent~ ComponentClass
    +FLevelBuilderOpeningSpec Spec
    +TArray~FOpeningPartDesc~ Parts
  }
  class ULevelBuilderSettings {
    +TSoftClassPtr~AActor~ DoorParentClass
    +TSoftClassPtr~AActor~ WindowParentClass
    +TSoftClassPtr~UActorComponent~ OpeningComponentClass
  }
  class FLevelBuilderResult {
    +bool bSuccess
    +TMap~FName,int32~ Counts
    +TArray~FString~ Messages
  }
  class ULevelBuilderTestRunner {
    +RunBench(Options) int32
    +RunRecord(Options) int32
    +RunAll(Options) int32
    +GetLastReportPath() FString
    #LaunchGame(Params, Timeout) int32
    -BenchOne(Seq) Json
    -RecordOne(Seq, Preset) Json
  }
  class LevelBuilderTestLogic {
    <<namespace>>
    +SegmentsFromMarkers(Markers, End)
    +AggregateCsv(Csv, Segments)
    +MeanAbsDiff(A, B, Uv) double
    +CountColorDots(Pixels) int32
    +IsSafeArg(Value) bool
  }
  class ULevelBuilderTestCommandlet {
    +Main(Params) int32
  }
  ULevelBuilderTestCommandlet --> ULevelBuilderTestRunner : 헤드리스
  ULevelBuilderTestRunner ..> LevelBuilderTestLogic : 구간·집계·판정
  ULevelBuilder *-- FLevelBuilderManifest
  ULevelBuilder --> UOpeningBlueprintBuilder : 맡김
  ULevelBuilder ..> FLevelBuilderMeshImporter
  UOpeningBlueprintBuilder ..> FLevelBuilderMeshImporter
  FLevelBuilderManifest *-- FOpeningBlueprintDesc
  UOpeningBlueprintBuilder *-- FOpeningBlueprintDesc
  UOpeningBlueprintBuilder ..> ULevelBuilderSettings : 기본 클래스
  ULevelBuilder ..> FLevelBuilderResult
  UOpeningBlueprintBuilder ..> FLevelBuilderResult
```
