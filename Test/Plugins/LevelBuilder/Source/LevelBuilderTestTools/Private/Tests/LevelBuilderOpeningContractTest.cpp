// 계약 검사: ILevelBuilderOpening 구현체를 자동으로 찾아 구현체마다 테스트 한 줄로 검사한다.
// - LevelBuilder.Contract.<클래스>: 클래스 계약(C++ 구현 클래스, 그 계층의 BP, BP 가 직접 구현한 것)
// - LevelBuilder.ContractBuilt.<BP>: 빌더가 만든 문·창 BP(생성 경로의 BP 를 로드해 저장된 명세대로 열리는지)
// 게임 구현을 모르므로 계약 함수(Execute_*)와 도우미로만 부른다.

#include "AssetRegistry/AssetRegistryModule.h"
#include "AssetRegistry/IAssetRegistry.h"
#include "Components/ActorComponent.h"
#include "Components/SceneComponent.h"
#include "Engine/Blueprint.h"
#include "Engine/BlueprintGeneratedClass.h"
#include "Engine/SCS_Node.h"
#include "Engine/SimpleConstructionScript.h"
#include "GameFramework/Actor.h"
#include "LevelBuilderOpeningComponent.h"
#include "LevelBuilderRuntimeLibrary.h"
#include "LevelBuilderTestDoubleOpening.h"
#include "LevelBuilderTestRig.h"
#include "LevelBuilderTestWorld.h"
#include "Misc/AutomationTest.h"
#include "UObject/UObjectIterator.h"

#if WITH_DEV_AUTOMATION_TESTS

namespace LevelBuilderContract
{
	constexpr EAutomationTestFlags Flags = EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter;
	constexpr float AngleTolDeg = 0.1f;
	constexpr float DistTolCm = 0.1f;
	constexpr float MaxInterpSeconds = 10.f;
	constexpr float TickSeconds = 0.1f;
	const TCHAR* DiscoveryCommand = TEXT("__discovery__");

	/** 생성 BP 를 찾는 경로(검사 2): 공간 출력과 에디터 테스트 임시 경로 */
	const TCHAR* BuiltRoots[] = {TEXT("/Game/Spaces"), TEXT("/Game/__LevelBuilderTest")};

	bool IsTestable(const UClass* Class)
	{
		if (!Class || Class->HasAnyClassFlags(CLASS_Abstract | CLASS_Deprecated | CLASS_NewerVersionExists | CLASS_Interface))
		{
			return false;
		}
		const FString Name = Class->GetName();
		if (Name.StartsWith(TEXT("SKEL_")) || Name.StartsWith(TEXT("REINST_")) || Name.StartsWith(TEXT("TRASHCLASS_")))
		{
			return false;
		}
		return Class->IsChildOf(AActor::StaticClass()) || Class->IsChildOf(UActorComponent::StaticClass());
	}

	/** 메모리에 있는 C++ 구현 클래스 */
	TArray<UClass*> NativeImplementers()
	{
		TArray<UClass*> Out;
		for (TObjectIterator<UClass> It; It; ++It)
		{
			UClass* Class = *It;
			if (Class->HasAnyClassFlags(CLASS_Native) && IsTestable(Class)
				&& Class->ImplementsInterface(ULevelBuilderOpening::StaticClass()))
			{
				Out.Add(Class);
			}
		}
		Out.Sort([](const UClass& A, const UClass& B) { return A.GetName() < B.GetName(); });
		return Out;
	}

	/** 태그 값(예: /Script/CoreUObject.Class'/Script/Mod.Foo')에서 오브젝트 경로만 꺼낸다 */
	FString TagObjectPath(const FString& Value)
	{
		return FPackageName::ExportTextPathToObjectPath(Value);
	}

	/**
	 * BP 구현체(로드 없이 에셋 레지스트리로): 부모가 C++ 구현 클래스의 계층이거나, ImplementedInterfaces 에 계약이 있는 BP.
	 * ImplementedInterfaces 는 BP 가 직접 더한 인터페이스만 기록하므로 부모 계층도 함께 본다.
	 */
	TArray<FString> BlueprintImplementers(const TArray<UClass*>& Natives)
	{
		IAssetRegistry& Registry = FModuleManager::LoadModuleChecked<FAssetRegistryModule>("AssetRegistry").Get();
		Registry.SearchAllAssets(true);
		TSet<FString> NativePaths;
		for (const UClass* Class : Natives)
		{
			NativePaths.Add(Class->GetPathName());
		}
		const FString InterfaceName = ULevelBuilderOpening::StaticClass()->GetName();

		TArray<FAssetData> Assets;
		Registry.GetAssetsByClass(UBlueprint::StaticClass()->GetClassPathName(), Assets, true);
		TArray<FString> Out;
		for (const FAssetData& Asset : Assets)
		{
			const FString Parent = TagObjectPath(Asset.GetTagValueRef<FString>(FBlueprintTags::NativeParentClassPath));
			const FString Interfaces = Asset.GetTagValueRef<FString>(FBlueprintTags::ImplementedInterfaces);
			if (NativePaths.Contains(Parent) || Interfaces.Contains(InterfaceName))
			{
				Out.Add(Asset.GetSoftObjectPath().ToString());
			}
		}
		Out.Sort();
		return Out;
	}

	/** 생성 경로의 BP(태그로 거르지 않음: 구현체가 컴포넌트 템플릿에 있을 수 있다) */
	TArray<FAssetData> BuiltBlueprints()
	{
		IAssetRegistry& Registry = FModuleManager::LoadModuleChecked<FAssetRegistryModule>("AssetRegistry").Get();
		Registry.SearchAllAssets(true);
		FARFilter Filter;
		Filter.ClassPaths.Add(UBlueprint::StaticClass()->GetClassPathName());
		Filter.bRecursiveClasses = true;
		Filter.bRecursivePaths = true;
		for (const TCHAR* Root : BuiltRoots)
		{
			Filter.PackagePaths.Add(Root);
		}
		TArray<FAssetData> Assets;
		Registry.GetAssets(Filter, Assets);
		Assets.RemoveAll([](const FAssetData& A) { return !A.PackagePath.ToString().EndsWith(TEXT("/Blueprints")); });
		Assets.Sort([](const FAssetData& A, const FAssetData& B) { return A.AssetName.LexicalLess(B.AssetName); });
		return Assets;
	}

	/** 생성 클래스 CDO 나 SCS 템플릿에 구현체가 있는가 */
	bool BlueprintHasImplementer(const UBlueprint* BP)
	{
		const UClass* Generated = BP ? BP->GeneratedClass.Get() : nullptr;
		if (!Generated)
		{
			return false;
		}
		if (Generated->ImplementsInterface(ULevelBuilderOpening::StaticClass()))
		{
			return true;
		}
		for (const UBlueprintGeneratedClass* Class = Cast<UBlueprintGeneratedClass>(Generated); Class;
			Class = Cast<UBlueprintGeneratedClass>(Class->GetSuperClass()))
		{
			if (!Class->SimpleConstructionScript)
			{
				continue;
			}
			for (const USCS_Node* Node : Class->SimpleConstructionScript->GetAllNodes())
			{
				if (Node && Node->ComponentClass && Node->ComponentClass->ImplementsInterface(ULevelBuilderOpening::StaticClass()))
				{
					return true;
				}
			}
		}
		const AActor* CDO = Cast<AActor>(Generated->GetDefaultObject());
		if (CDO)
		{
			for (const UActorComponent* Comp : CDO->GetComponents())
			{
				if (Comp && Comp->Implements<ULevelBuilderOpening>())
				{
					return true;
				}
			}
		}
		return false;
	}

	/** 부품 하나가 기대 자세인지(상대 변환) */
	bool PartAt(FAutomationTestBase& Test, AActor* Actor, const FLevelBuilderPartSpec& Part, const FTransform& Closed,
		float Alpha, const FString& What)
	{
		const USceneComponent* Comp = ULevelBuilderRuntimeLibrary::FindPartComponent(Actor, Part.ComponentName);
		if (!Comp)
		{
			Test.AddError(FString::Printf(TEXT("%s: part '%s' missing"), *What, *Part.ComponentName.ToString()));
			return false;
		}
		const FTransform Want = Part.Motion.Evaluate(Closed, Alpha);
		const FTransform Got = Comp->GetRelativeTransform();
		const float AngleDeg = FMath::RadiansToDegrees(Got.GetRotation().AngularDistance(Want.GetRotation()));
		const float Dist = FVector::Dist(Got.GetLocation(), Want.GetLocation());
		if (AngleDeg > AngleTolDeg || Dist > DistTolCm)
		{
			Test.AddError(FString::Printf(TEXT("%s: part '%s' at alpha %.2f off by %.3f deg / %.3f cm"), *What,
				*Part.ComponentName.ToString(), Alpha, AngleDeg, Dist));
			return false;
		}
		return true;
	}

	/** 구현체가 액터 쪽에 오도록: 액터 클래스면 스폰, 컴포넌트 클래스면 빈 액터에 붙인다 */
	AActor* SpawnSubject(FAutomationTestBase& Test, const FLevelBuilderTestWorld& W, UClass* Class)
	{
		if (Class->IsChildOf(UActorComponent::StaticClass()))
		{
			AActor* Actor = W.Spawn(AActor::StaticClass());
			LevelBuilderTestRig::EnsureRoot(Actor);
			LevelBuilderTestRig::AddComponent(Actor, Class, TEXT("ContractSubject"));
			return Actor;
		}
		AActor* Actor = W.Spawn(Class);
		if (!Actor)
		{
			Test.AddError(FString::Printf(TEXT("cannot spawn %s"), *Class->GetPathName()));
		}
		return Actor;
	}

	/** 검사 1: 클래스 계약 */
	void CheckClassContract(FAutomationTestBase& Test, UClass* Class)
	{
		// 게임 구현의 부품 없음 경고는 무시하고(문구를 모른다), 결과 자세로 판정한다
		Test.AddExpectedMessage(LevelBuilderTestRig::Missing.ToString(), ELogVerbosity::Warning,
			EAutomationExpectedMessageFlags::Contains, -1);
		FLevelBuilderTestWorld W;
		AActor* Actor = SpawnSubject(Test, W, Class);
		if (!Actor)
		{
			return;
		}
		LevelBuilderTestRig::AddTestParts(Actor);
		UObject* Impl = ULevelBuilderRuntimeLibrary::FindOpening(Actor);
		if (!Test.TestNotNull(TEXT("implementer found on subject"), Impl))
		{
			return;
		}

		const FLevelBuilderOpeningSpec Spec = LevelBuilderTestRig::MakeSpec();
		{
			FEditorScriptExecutionGuard Guard;
			ILevelBuilderOpening::Execute_ApplyOpeningSpec(Impl, Spec);
		}
		FLevelBuilderOpeningSpec Got;
		ULevelBuilderRuntimeLibrary::GetActorOpeningSpec(Actor, Got);
		Test.TestTrue(TEXT("GetOpeningSpec returns what ApplyOpeningSpec got"), Got == Spec);

		const FLevelBuilderPartSpec& SwingPanel = Spec.Parts[0];
		const FLevelBuilderPartSpec& SlidePanel = Spec.Parts[1];
		const FName Unknown(TEXT("NoSuchPart"));
		auto PartAmount = [Actor](FName Name) { return ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, Name); };

		// 부품 상태는 명세를 받은 순간부터 있다(Set 전에도 0)
		Test.TestNearlyEqual(TEXT("swing panel amount before any set"), PartAmount(SwingPanel.ComponentName), 0.f, 0.001f);
		Test.TestNearlyEqual(TEXT("slide panel amount before any set"), PartAmount(SlidePanel.ComponentName), 0.f, 0.001f);
		Test.TestNearlyEqual(TEXT("unknown part amount is -1"), PartAmount(Unknown), -1.f, 0.001f);
		Test.TestNearlyEqual(TEXT("fixed part amount is 0"), PartAmount(LevelBuilderTestRig::Frame), 0.f, 0.001f);
		auto CheckPose = [&](float Alpha, const TCHAR* What)
		{
			PartAt(Test, Actor, SwingPanel, LevelBuilderTestRig::SwingPanelClosed(), Alpha, What);
			PartAt(Test, Actor, SlidePanel, LevelBuilderTestRig::SlidePanelClosed(), Alpha, What);
		};

		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 1.f, true);
		Test.TestNearlyEqual(TEXT("instant open amount"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 1.f, 0.001f);
		CheckPose(1.f, TEXT("instant open"));

		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.f, true);
		Test.TestNearlyEqual(TEXT("instant close amount"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 0.f, 0.001f);
		CheckPose(0.f, TEXT("instant close"));

		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 2.f, true);
		Test.TestNearlyEqual(TEXT("2 clamps to 1"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 1.f, 0.001f);
		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, -1.f, true);
		Test.TestNearlyEqual(TEXT("-1 clamps to 0"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 0.f, 0.001f);

		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 1.f, false);
		for (float T = 0.f; T < MaxInterpSeconds && ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor) < 1.f - 1e-3f;
			T += TickSeconds)
		{
			W.Tick(TickSeconds);
		}
		Test.TestNearlyEqual(TEXT("interpolated open reaches 1 within 10 s"),
			ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 1.f, 0.001f);
		CheckPose(1.f, TEXT("interpolated open"));

		// 부품별: 한 부품만 열고, 다른 부품은 닫힌 자세 그대로
		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.f, true);
		ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SwingPanel.ComponentName, 1.f, true);
		Test.TestNearlyEqual(TEXT("part open: swing panel 1"), PartAmount(SwingPanel.ComponentName), 1.f, 0.001f);
		Test.TestNearlyEqual(TEXT("part open: slide panel 0"), PartAmount(SlidePanel.ComponentName), 0.f, 0.001f);
		Test.TestNearlyEqual(TEXT("part open: whole amount is the max"),
			ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 1.f, 0.001f);
		PartAt(Test, Actor, SwingPanel, LevelBuilderTestRig::SwingPanelClosed(), 1.f, TEXT("swing panel alone open"));
		PartAt(Test, Actor, SlidePanel, LevelBuilderTestRig::SlidePanelClosed(), 0.f, TEXT("swing panel alone open"));

		ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SlidePanel.ComponentName, 0.5f, true);
		Test.TestNearlyEqual(TEXT("second part: slide panel 0.5"), PartAmount(SlidePanel.ComponentName), 0.5f, 0.001f);
		Test.TestNearlyEqual(TEXT("second part: swing panel kept 1"), PartAmount(SwingPanel.ComponentName), 1.f, 0.001f);
		PartAt(Test, Actor, SlidePanel, LevelBuilderTestRig::SlidePanelClosed(), 0.5f, TEXT("slide panel half"));

		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.25f, true);
		Test.TestNearlyEqual(TEXT("whole set reaches swing panel"), PartAmount(SwingPanel.ComponentName), 0.25f, 0.001f);
		Test.TestNearlyEqual(TEXT("whole set reaches slide panel"), PartAmount(SlidePanel.ComponentName), 0.25f, 0.001f);

		// 모르는 부품·고정 부품 Set 은 무시(경고 문구는 구현마다 달라 판정하지 않는다)
		Test.AddExpectedMessage(Unknown.ToString(), ELogVerbosity::Warning, EAutomationExpectedMessageFlags::Contains, -1);
		Test.AddExpectedMessage(LevelBuilderTestRig::Frame.ToString(), ELogVerbosity::Warning,
			EAutomationExpectedMessageFlags::Contains, -1);
		ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, Unknown, 1.f, true);
		ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, LevelBuilderTestRig::Frame, 1.f, true);
		Test.TestNearlyEqual(TEXT("ignored sets: fixed part still 0"), PartAmount(LevelBuilderTestRig::Frame), 0.f, 0.001f);
		Test.TestNearlyEqual(TEXT("ignored sets: swing panel kept"), PartAmount(SwingPanel.ComponentName), 0.25f, 0.001f);
		CheckPose(0.25f, TEXT("after ignored part sets"));

		// 부품별 보간: 그 부품만 10 s 안에 도달, 다른 부품은 그대로
		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.f, true);
		ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SlidePanel.ComponentName, 1.f, false);
		for (float T = 0.f; T < MaxInterpSeconds && PartAmount(SlidePanel.ComponentName) < 1.f - 1e-3f; T += TickSeconds)
		{
			W.Tick(TickSeconds);
		}
		Test.TestNearlyEqual(TEXT("interpolated part open reaches 1"), PartAmount(SlidePanel.ComponentName), 1.f, 0.001f);
		Test.TestNearlyEqual(TEXT("interpolated part open: swing panel stays 0"), PartAmount(SwingPanel.ComponentName), 0.f, 0.001f);
		PartAt(Test, Actor, SlidePanel, LevelBuilderTestRig::SlidePanelClosed(), 1.f, TEXT("slide panel alone interpolated"));
		PartAt(Test, Actor, SwingPanel, LevelBuilderTestRig::SwingPanelClosed(), 0.f, TEXT("slide panel alone interpolated"));

		// 명세에 액터에 없는 부품이 있어도 크래시 없이 나머지가 움직인다
		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.f, true);
		{
			FEditorScriptExecutionGuard Guard;
			ILevelBuilderOpening::Execute_ApplyOpeningSpec(Impl, LevelBuilderTestRig::MakeSpec(true));
		}
		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 1.f, true);
		CheckPose(1.f, TEXT("open with a missing part"));
	}

	/** 검사 2: 생성된 BP 가 저장된 명세대로 열리고 닫힌다 */
	void CheckBuiltBlueprint(FAutomationTestBase& Test, const FString& ObjectPath)
	{
		UBlueprint* BP = LoadObject<UBlueprint>(nullptr, *ObjectPath);
		if (!Test.TestNotNull(TEXT("blueprint loads"), BP))
		{
			return;
		}
		if (!BlueprintHasImplementer(BP))
		{
			Test.AddInfo(FString::Printf(TEXT("%s has no opening implementer: not a target, skipped"), *BP->GetName()));
			return;
		}
		FLevelBuilderTestWorld W;
		AActor* Actor = W.Spawn(BP->GeneratedClass);
		if (!Test.TestNotNull(TEXT("blueprint spawns"), Actor))
		{
			return;
		}
		FLevelBuilderOpeningSpec Spec;
		if (!Test.TestTrue(TEXT("implementer found"), ULevelBuilderRuntimeLibrary::GetActorOpeningSpec(Actor, Spec)))
		{
			return;
		}
		Test.TestTrue(TEXT("stored spec has parts"), Spec.Parts.Num() > 0);
		Test.TestEqual(TEXT("stored spec id is the blueprint name"), Spec.Id, FName(*BP->GetName()));

		TMap<FName, FTransform> Closed;
		for (const FLevelBuilderPartSpec& Part : Spec.Parts)
		{
			const USceneComponent* Comp = ULevelBuilderRuntimeLibrary::FindPartComponent(Actor, Part.ComponentName);
			if (Test.TestNotNull(*FString::Printf(TEXT("part '%s' exists"), *Part.ComponentName.ToString()), Comp))
			{
				Closed.Add(Part.ComponentName, Comp->GetRelativeTransform());
			}
		}
		// 저장된 BP 를 스폰한 직후(ApplyOpeningSpec 이 다시 불리지 않음)에도 부품 상태가 0 이다
		TArray<const FLevelBuilderPartSpec*> Moving;
		for (const FLevelBuilderPartSpec& Part : Spec.Parts)
		{
			Test.TestNearlyEqual(*FString::Printf(TEXT("part '%s' amount 0 after spawn"), *Part.ComponentName.ToString()),
				ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, Part.ComponentName), 0.f, 0.001f);
			if (Part.Motion.Type != ELevelBuilderMotionType::None)
			{
				Moving.Add(&Part);
			}
		}

		// 움직이는 부품이 둘 이상이면 하나씩만 열어 나머지가 닫힌 자세 그대로인지 본다
		if (Moving.Num() >= 2)
		{
			for (const FLevelBuilderPartSpec* Opened : Moving)
			{
				const FString What = FString::Printf(TEXT("only '%s' open"), *Opened->ComponentName.ToString());
				ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, Opened->ComponentName, 1.f, true);
				for (const FLevelBuilderPartSpec* Part : Moving)
				{
					if (const FTransform* C = Closed.Find(Part->ComponentName))
					{
						PartAt(Test, Actor, *Part, *C, Part == Opened ? 1.f : 0.f, What);
					}
				}
				ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, Opened->ComponentName, 0.f, true);
			}
		}

		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 1.f, true);
		for (const FLevelBuilderPartSpec& Part : Spec.Parts)
		{
			if (const FTransform* C = Closed.Find(Part.ComponentName))
			{
				PartAt(Test, Actor, Part, *C, 1.f, TEXT("open"));
			}
		}
		ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.f, true);
		for (const FLevelBuilderPartSpec& Part : Spec.Parts)
		{
			if (const FTransform* C = Closed.Find(Part.ComponentName))
			{
				PartAt(Test, Actor, Part, *C, 0.f, TEXT("closed again"));
			}
		}
	}
}

IMPLEMENT_COMPLEX_AUTOMATION_TEST(FLevelBuilderOpeningContractTest, "LevelBuilder.Contract", LevelBuilderContract::Flags)

void FLevelBuilderOpeningContractTest::GetTests(TArray<FString>& OutBeautifiedNames, TArray<FString>& OutTestCommands) const
{
	using namespace LevelBuilderContract;
	OutBeautifiedNames.Add(TEXT("Discovery"));
	OutTestCommands.Add(DiscoveryCommand);
	const TArray<UClass*> Natives = NativeImplementers();
	for (const UClass* Class : Natives)
	{
		OutBeautifiedNames.Add(Class->GetName());
		OutTestCommands.Add(Class->GetPathName());
	}
	for (const FString& Path : BlueprintImplementers(Natives))
	{
		OutBeautifiedNames.Add(FSoftObjectPath(Path).GetAssetName());
		OutTestCommands.Add(Path);
	}
}

bool FLevelBuilderOpeningContractTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderContract;
	if (Parameters == DiscoveryCommand)
	{
		// 적어도 내장 컴포넌트와 테스트 대역이 잡혀야 한다(0 이면 찾는 방법이 깨진 것)
		const TArray<UClass*> Natives = NativeImplementers();
		const TArray<FString> Blueprints = BlueprintImplementers(Natives);
		AddInfo(FString::Printf(TEXT("implementers: %d native, %d blueprint"), Natives.Num(), Blueprints.Num()));
		TestTrue(TEXT("built-in component found"), Natives.Contains(ULevelBuilderOpeningComponent::StaticClass()));
		TestTrue(TEXT("test double found"), Natives.Contains(ALevelBuilderTestDoubleOpening::StaticClass()));
		return true;
	}
	UClass* Class = LoadObject<UClass>(nullptr, *Parameters);
	if (!Class)
	{
		if (const UBlueprint* BP = LoadObject<UBlueprint>(nullptr, *Parameters))
		{
			Class = BP->GeneratedClass;
		}
	}
	if (!TestNotNull(TEXT("class loads"), Class))
	{
		return false;
	}
	CheckClassContract(*this, Class);
	return true;
}

IMPLEMENT_COMPLEX_AUTOMATION_TEST(FLevelBuilderBuiltBlueprintTest, "LevelBuilder.ContractBuilt", LevelBuilderContract::Flags)

void FLevelBuilderBuiltBlueprintTest::GetTests(TArray<FString>& OutBeautifiedNames, TArray<FString>& OutTestCommands) const
{
	const TArray<FAssetData> Assets = LevelBuilderContract::BuiltBlueprints();
	if (Assets.IsEmpty())
	{
		OutBeautifiedNames.Add(TEXT("None"));
		OutTestCommands.Add(FString());
		return;
	}
	for (const FAssetData& Asset : Assets)
	{
		OutBeautifiedNames.Add(Asset.AssetName.ToString());
		OutTestCommands.Add(Asset.GetSoftObjectPath().ToString());
	}
}

bool FLevelBuilderBuiltBlueprintTest::RunTest(const FString& Parameters)
{
	if (Parameters.IsEmpty())
	{
		AddInfo(TEXT("no built opening blueprints yet: skipped"));
		return true;
	}
	LevelBuilderContract::CheckBuiltBlueprint(*this, Parameters);
	return true;
}

#endif // WITH_DEV_AUTOMATION_TESTS
