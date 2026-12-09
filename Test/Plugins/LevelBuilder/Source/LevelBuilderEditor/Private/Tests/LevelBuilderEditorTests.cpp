// 에디터 모듈 테스트(LevelBuilder.Editor.*). 임시 경로 /Game/__LevelBuilderTest 에 만들고 시작·끝에 지운다.
// 메시는 엔진 기본 큐브를 써서 FBX 없이 돈다. 기대값은 계획 수치(Z +90°)와 명세에 넣은 리터럴이다.

#include "AssetRegistry/AssetRegistryModule.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/Blueprint.h"
#include "Engine/SCS_Node.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "FileHelpers.h"
#include "GameFramework/Actor.h"
#include "HAL/FileManager.h"
#include "LevelBuilder.h"
#include "LevelBuilderManifest.h"
#include "LevelBuilderOpeningComponent.h"
#include "LevelBuilderRuntimeLibrary.h"
#include "LevelBuilderSettings.h"
#include "LevelBuilderTestDoubleOpening.h"
#include "LevelBuilderTestWorld.h"
#include "Misc/AutomationTest.h"
#include "Misc/Paths.h"
#include "ObjectTools.h"
#include "OpeningBlueprintBuilder.h"
#include "PackageTools.h"

#if WITH_DEV_AUTOMATION_TESTS

namespace LevelBuilderEditorTests
{
	constexpr EAutomationTestFlags Flags = EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter;
	const TCHAR* TestRoot = TEXT("/Game/__LevelBuilderTest");
	const TCHAR* Cube = TEXT("/Engine/BasicShapes/Cube.Cube");

	/** 임시 경로를 지운다(열린 맵이 그 안이면 빈 맵을 먼저 연다) */
	void CleanTestRoot()
	{
		UEditorLoadingAndSavingUtils::NewBlankMap(false);
		IAssetRegistry& Registry = FModuleManager::LoadModuleChecked<FAssetRegistryModule>("AssetRegistry").Get();
		Registry.ScanPathsSynchronous({TestRoot}, true);
		TArray<FAssetData> Assets;
		Registry.GetAssetsByPath(FName(TestRoot), Assets, true);
		if (!Assets.IsEmpty())
		{
			ObjectTools::DeleteAssets(Assets, false);
		}
		const FString Dir = FPaths::ProjectContentDir() / TEXT("__LevelBuilderTest");
		IFileManager::Get().DeleteDirectory(*Dir, false, true);
	}

	/** 테스트 시작·끝 정리 */
	struct FScopedTestRoot
	{
		FScopedTestRoot() { CleanTestRoot(); }
		~FScopedTestRoot() { CleanTestRoot(); }
	};

	/** 설정을 잠시 바꾸고 되돌린다 */
	struct FScopedComponentSetting
	{
		TSoftClassPtr<UActorComponent> Saved;
		explicit FScopedComponentSetting(UClass* Class)
		{
			ULevelBuilderSettings* S = GetMutableDefault<ULevelBuilderSettings>();
			Saved = S->OpeningComponentClass;
			S->OpeningComponentClass = Class;
		}
		~FScopedComponentSetting() { GetMutableDefault<ULevelBuilderSettings>()->OpeningComponentClass = Saved; }
	};

	FLevelBuilderMeshDesc CubeMesh(const FString& Name)
	{
		FLevelBuilderMeshDesc M;
		M.Name = Name;
		M.Asset = Cube;
		return M;
	}

	/** 문 BP 설명: Frame(고정), Left(Z +90° 회전, (50,0,0)), Left_Glass(Left 아래) */
	FOpeningBlueprintDesc DoorDesc(FName Name)
	{
		FOpeningBlueprintDesc D;
		D.BlueprintName = Name;
		D.Kind = ELevelBuilderOpeningKind::Door;

		FOpeningPartDesc Frame;
		Frame.Name = TEXT("Frame");
		Frame.Mesh = TEXT("SM_Test_Cube");
		D.Parts.Add(Frame);

		FOpeningPartDesc Panel;
		Panel.Name = TEXT("Left");
		Panel.Mesh = TEXT("SM_Test_Cube");
		Panel.Location = FVector(50, 0, 0);
		Panel.Movable = true;
		D.Parts.Add(Panel);

		FOpeningPartDesc Glass;
		Glass.Name = TEXT("Left_Glass");
		Glass.Mesh = TEXT("SM_Test_Cube");
		Glass.Parent = TEXT("Left");
		Glass.Movable = true;
		D.Parts.Add(Glass);

		FLevelBuilderPartSpec PanelSpec;
		PanelSpec.ComponentName = TEXT("Left");
		PanelSpec.Role = ELevelBuilderPartRole::Panel;
		PanelSpec.Motion.Type = ELevelBuilderMotionType::Rotate;
		PanelSpec.Motion.Axis = FVector::UpVector;
		PanelSpec.Motion.OpenAngleDeg = 90.f;
		D.Spec.Parts.Add(PanelSpec);
		return D;
	}

	FString BlueprintObjectPath(FName Name)
	{
		return FString::Printf(TEXT("%s/Blueprints/%s.%s"), TestRoot, *Name.ToString(), *Name.ToString());
	}

	/** 패키지를 메모리에서 내린 뒤 다시 읽는다(저장된 값만 남는지 보려고) */
	UBlueprint* ReloadBlueprint(FName Name)
	{
		const FString PackageName = FString::Printf(TEXT("%s/Blueprints/%s"), TestRoot, *Name.ToString());
		if (UPackage* Package = FindPackage(nullptr, *PackageName))
		{
			UPackageTools::UnloadPackages({Package});
		}
		CollectGarbage(GARBAGE_COLLECTION_KEEPFLAGS);
		return LoadObject<UBlueprint>(nullptr, *BlueprintObjectPath(Name));
	}

	FLevelBuilderResult BuildDoors(const TArray<FOpeningBlueprintDesc>& Descs)
	{
		UOpeningBlueprintBuilder* Builder = NewObject<UOpeningBlueprintBuilder>();
		Builder->SetDescs(TestRoot, {CubeMesh(TEXT("SM_Test_Cube"))}, Descs);
		return Builder->Build();
	}

	FString Join(const TArray<FString>& Lines)
	{
		return FString::Join(Lines, TEXT(" | "));
	}
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderManifestTest, "LevelBuilder.Editor.Manifest", LevelBuilderEditorTests::Flags)

bool FLevelBuilderManifestTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderEditorTests;
	FLevelBuilderManifest M;
	M.Root = TestRoot;
	M.AssetName = TEXT("Test");
	M.Meshes.Add(CubeMesh(TEXT("SM_Test_Cube")));
	M.Blueprints.Add(DoorDesc(TEXT("BP_Test_Door")));
	FLevelBuilderPlacement Wall;
	Wall.Label = TEXT("Wall_W1");
	Wall.Mesh = TEXT("SM_Test_Cube");
	Wall.Location = FVector(100, 200, 0);
	Wall.Rotation = FRotator(0, 90, 0);
	Wall.Tags = {TEXT("Space:test")};
	M.Packed.Add(Wall);

	FLevelBuilderManifest Back;
	FString Error;
	TestTrue(TEXT("round trip parses"), LevelBuilderManifestIO::Parse(LevelBuilderManifestIO::ToJson(M), Back, Error));
	TestEqual(TEXT("round trip root"), Back.Root, M.Root);
	TestEqual(TEXT("round trip wall location"), Back.Packed[0].Location, FVector(100, 200, 0));
	TestEqual(TEXT("round trip wall yaw"), Back.Packed[0].Rotation.Yaw, 90.0);
	TestTrue(TEXT("round trip spec"), Back.Blueprints[0].Spec == M.Blueprints[0].Spec);
	TestEqual(TEXT("round trip glass parent"), Back.Blueprints[0].Parts[2].Parent, FName(TEXT("Left")));

	const FString Old = TEXT("{\"SchemaVersion\": 2, \"Root\": \"/Game/X\"}");
	TestFalse(TEXT("other schema version is refused"), LevelBuilderManifestIO::Parse(Old, Back, Error));
	TestTrue(TEXT("refusal names the version"), Error.Contains(TEXT("SchemaVersion 2")));

	TArray<FString> Errors;
	TestTrue(TEXT("valid manifest"), LevelBuilderManifestIO::Validate(M, Errors));
	FLevelBuilderManifest Bad = M;
	Bad.Root = TEXT("/Game/../Engine");
	Bad.Packed[0].Mesh = TEXT("SM_Nope");
	Errors.Reset();
	TestFalse(TEXT("bad manifest"), LevelBuilderManifestIO::Validate(Bad, Errors));
	TestTrue(TEXT("root refused"), Join(Errors).Contains(TEXT("Root")));
	TestTrue(TEXT("unknown mesh refused"), Join(Errors).Contains(TEXT("SM_Nope")));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderBlueprintDefaultParentTest, "LevelBuilder.Editor.BlueprintBuilder.DefaultParent",
	LevelBuilderEditorTests::Flags)

bool FLevelBuilderBlueprintDefaultParentTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderEditorTests;
	FScopedTestRoot Clean;
	FScopedComponentSetting Setting(ULevelBuilderOpeningComponent::StaticClass());
	const FName Name(TEXT("BP_Test_Door"));
	const FLevelBuilderResult R = BuildDoors({DoorDesc(Name)});
	if (!TestTrue(FString::Printf(TEXT("build ok: %s"), *Join(R.Messages)), R.bSuccess))
	{
		return false;
	}
	TestEqual(TEXT("one blueprint"), R.Counts.FindRef(TEXT("Blueprints")), 1);
	TestEqual(TEXT("one delivery (component template)"), R.Counts.FindRef(TEXT("SpecDeliveries")), 1);

	// 저장 뒤 패키지를 내렸다 다시 읽어도 명세가 남는다
	UBlueprint* BP = ReloadBlueprint(Name);
	if (!TestNotNull(TEXT("blueprint reloads"), BP))
	{
		return false;
	}
	TestTrue(TEXT("parent is Actor"), BP->ParentClass == AActor::StaticClass());

	FLevelBuilderTestWorld W;
	AActor* Actor = W.Spawn(BP->GeneratedClass);
	FLevelBuilderOpeningSpec Spec;
	TestTrue(TEXT("implementer on spawned BP"), ULevelBuilderRuntimeLibrary::GetActorOpeningSpec(Actor, Spec));
	TestEqual(TEXT("spec id is the BP name"), Spec.Id, Name);
	TestEqual(TEXT("spec has the panel"), Spec.Parts.Num(), 1);

	USceneComponent* Panel = ULevelBuilderRuntimeLibrary::FindPartComponent(Actor, TEXT("Left"));
	USceneComponent* Glass = ULevelBuilderRuntimeLibrary::FindPartComponent(Actor, TEXT("Left_Glass"));
	TestNotNull(TEXT("frame component"), ULevelBuilderRuntimeLibrary::FindPartComponent(Actor, TEXT("Frame")));
	if (!TestNotNull(TEXT("panel component"), Panel) || !TestNotNull(TEXT("glass component"), Glass))
	{
		return false;
	}
	TestTrue(TEXT("glass under panel"), Glass->GetAttachParent() == Panel);
	TestEqual(TEXT("panel movable"), Panel->Mobility.GetValue(), EComponentMobility::Movable);
	TestEqual(TEXT("panel at (50,0,0)"), Panel->GetRelativeLocation(), FVector(50, 0, 0));

	TestTrue(TEXT("opens"), ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 1.f, true));
	TestTrue(TEXT("panel yaw 90"), Panel->GetRelativeRotation().Equals(FRotator(0, 90, 0), 0.1f));
	ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.f, true);
	TestTrue(TEXT("panel closed"), Panel->GetRelativeRotation().Equals(FRotator::ZeroRotator, 0.1f));

	// 같은 이름으로 다시 빌드하면 갱신한다(단독 실행)
	const FLevelBuilderResult Again = BuildDoors({DoorDesc(Name)});
	TestTrue(TEXT("rebuild updates"), Again.bSuccess);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderBlueprintActorParentTest, "LevelBuilder.Editor.BlueprintBuilder.ActorParent",
	LevelBuilderEditorTests::Flags)

bool FLevelBuilderBlueprintActorParentTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderEditorTests;
	FScopedTestRoot Clean;
	FScopedComponentSetting NoComponent(nullptr); // 액터 방식 게임: 부모가 계약을 구현
	const FName Name(TEXT("BP_Test_DoubleDoor"));
	FOpeningBlueprintDesc Desc = DoorDesc(Name);
	Desc.ParentClass = FSoftClassPath(ALevelBuilderTestDoubleOpening::StaticClass());
	const FLevelBuilderResult R = BuildDoors({Desc});
	if (!TestTrue(FString::Printf(TEXT("build ok: %s"), *Join(R.Messages)), R.bSuccess))
	{
		return false;
	}
	TestEqual(TEXT("one delivery (generated CDO)"), R.Counts.FindRef(TEXT("SpecDeliveries")), 1);

	UBlueprint* BP = ReloadBlueprint(Name);
	if (!TestNotNull(TEXT("blueprint reloads"), BP))
	{
		return false;
	}
	TestTrue(TEXT("parent is the test actor"), BP->ParentClass == ALevelBuilderTestDoubleOpening::StaticClass());
	const auto* Cdo = Cast<ALevelBuilderTestDoubleOpening>(BP->GeneratedClass->GetDefaultObject());
	TestEqual(TEXT("generated CDO kept the spec id"), Cdo->LastSpec.Id, Name);
	const auto* ParentCdo = GetDefault<ALevelBuilderTestDoubleOpening>();
	TestTrue(TEXT("parent CDO untouched"), ParentCdo->LastSpec.Id.IsNone());

	FLevelBuilderTestWorld W;
	auto* Actor = Cast<ALevelBuilderTestDoubleOpening>(W.Spawn(BP->GeneratedClass));
	TestNotNull(TEXT("panel under native root"), ULevelBuilderRuntimeLibrary::FindPartComponent(Actor, TEXT("Left")));
	ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 1.f, true);
	TestEqual(TEXT("double got the call"), Actor->LastAlpha, 1.f);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderBlueprintNoImplementerTest, "LevelBuilder.Editor.BlueprintBuilder.NoImplementer",
	LevelBuilderEditorTests::Flags)

bool FLevelBuilderBlueprintNoImplementerTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderEditorTests;
	FScopedTestRoot Clean;
	FScopedComponentSetting NoComponent(nullptr);
	const FLevelBuilderResult R = BuildDoors({DoorDesc(TEXT("BP_Test_Plain"))});
	TestFalse(TEXT("fails without an implementer"), R.bSuccess);
	TestTrue(TEXT("says why"), Join(R.Messages).Contains(TEXT("no ILevelBuilderOpening implementer")));

	FOpeningBlueprintDesc BadParent = DoorDesc(TEXT("BP_Test_BadParent"));
	BadParent.ParentClass = FSoftClassPath(TEXT("/Script/Engine.StaticMeshComponent"));
	const FLevelBuilderResult R2 = BuildDoors({BadParent});
	TestFalse(TEXT("non-actor parent fails"), R2.bSuccess);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderSmallLevelTest, "LevelBuilder.Editor.LevelBuilder.SmallManifest",
	LevelBuilderEditorTests::Flags)

bool FLevelBuilderSmallLevelTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderEditorTests;
	FScopedTestRoot Clean;
	FScopedComponentSetting Setting(ULevelBuilderOpeningComponent::StaticClass());

	FLevelBuilderManifest M;
	M.Root = TestRoot;
	M.AssetName = TEXT("Test");
	M.Meshes.Add(CubeMesh(TEXT("SM_Test_Cube")));
	M.Blueprints.Add(DoorDesc(TEXT("BP_Test_Door")));
	M.BuildingTags = {TEXT("Space:test")};
	for (int32 i = 0; i < 2; ++i)
	{
		FLevelBuilderPlacement Wall;
		Wall.Label = FString::Printf(TEXT("Wall_W%d"), i + 1);
		Wall.Mesh = TEXT("SM_Test_Cube");
		Wall.Location = FVector(0, 300.f * i, 0);
		M.Packed.Add(Wall);
	}
	FLevelBuilderOpeningPlacement Door;
	Door.Id = TEXT("D1");
	Door.Label = TEXT("Door_D1");
	Door.BlueprintName = TEXT("BP_Test_Door");
	Door.Location = FVector(0, 150, 0);
	Door.Tags = {TEXT("Space:test"), TEXT("Space.Elem:D1"), TEXT("Space.Kind:door")};
	M.Openings.Add(Door);
	FLevelBuilderPlacement Light;
	Light.Label = TEXT("RectLight_R01_1");
	Light.Light = TEXT("rect");
	Light.LightLumens = 800.f;
	Light.LightWidthCm = 30.f;
	Light.LightHeightCm = 120.f;
	Light.Location = FVector(0, 0, 250);
	Light.Rotation = FRotator(-90, 0, 0);
	Light.Mobility = TEXT("Movable");
	Light.Tags = {TEXT("Space:test"), TEXT("Space.Group:ceiling_devices")};
	M.Loose.Add(Light);

	ULevelBuilder* Builder = NewObject<ULevelBuilder>();
	Builder->SetManifest(M);
	const FLevelBuilderResult R = Builder->Build();
	if (!TestTrue(FString::Printf(TEXT("build ok: %s"), *Join(R.Messages)), R.bSuccess))
	{
		return false;
	}
	TestEqual(TEXT("PLA instances = packed placements"), R.Counts.FindRef(TEXT("PackedInstances")), 2);
	TestEqual(TEXT("one opening"), R.Counts.FindRef(TEXT("Openings")), 1);
	TestEqual(TEXT("one loose"), R.Counts.FindRef(TEXT("Loose")), 1);

	UWorld* World = UEditorLoadingAndSavingUtils::LoadMap(Builder->GetSpaceLevelPath());
	if (!TestNotNull(TEXT("space level loads"), World))
	{
		return false;
	}
	int32 Tagged = 0;
	AActor* DoorActor = nullptr;
	for (AActor* A : FActorRange(World))
	{
		if (A->ActorHasTag(TEXT("Space:test")))
		{
			++Tagged;
		}
		if (A->ActorHasTag(TEXT("Space.Elem:D1")))
		{
			DoorActor = A;
		}
	}
	TestEqual(TEXT("tagged actors: building + door + light"), Tagged, 3);
	if (!TestNotNull(TEXT("door placed"), DoorActor))
	{
		return false;
	}
	TestEqual(TEXT("door label"), DoorActor->GetActorLabel(), FString(TEXT("Door_D1")));
	TestTrue(TEXT("placed door opens"), ULevelBuilderRuntimeLibrary::SetActorOpenAmount(DoorActor, 1.f, true));
	const USceneComponent* Panel = ULevelBuilderRuntimeLibrary::FindPartComponent(DoorActor, TEXT("Left"));
	TestTrue(TEXT("placed panel yaw 90"), Panel && Panel->GetRelativeRotation().Equals(FRotator(0, 90, 0), 0.1f));
	UEditorLoadingAndSavingUtils::NewBlankMap(false);
	return true;
}

#endif // WITH_DEV_AUTOMATION_TESTS
