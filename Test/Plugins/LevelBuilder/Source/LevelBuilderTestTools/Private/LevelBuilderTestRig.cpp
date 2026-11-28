#include "LevelBuilderTestRig.h"

#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "GameFramework/Actor.h"

namespace LevelBuilderTestRig
{
	const FName Leaf(TEXT("TestLeaf"));
	const FName Sash(TEXT("TestSash"));
	const FName Missing(TEXT("TestMissing"));
	const FName Frame(TEXT("TestFrame"));

	FTransform LeafClosed()
	{
		return FTransform(FRotator::ZeroRotator, FVector(10, 0, 0));
	}

	FTransform SashClosed()
	{
		return FTransform(FRotator(0, 90, 0), FVector(0, 20, 100));
	}

	USceneComponent* EnsureRoot(AActor* Actor)
	{
		if (USceneComponent* Root = Actor->GetRootComponent())
		{
			return Root;
		}
		USceneComponent* Root = NewObject<USceneComponent>(Actor, TEXT("TestRoot"));
		Actor->SetRootComponent(Root);
		Actor->AddInstanceComponent(Root);
		Root->RegisterComponent();
		return Root;
	}

	UStaticMeshComponent* AddPart(AActor* Actor, FName Name, const FTransform& Relative)
	{
		USceneComponent* Root = EnsureRoot(Actor);
		UStaticMeshComponent* Mesh = NewObject<UStaticMeshComponent>(Actor, Name);
		Mesh->SetMobility(EComponentMobility::Movable);
		Mesh->SetupAttachment(Root);
		Mesh->SetRelativeTransform(Relative);
		Actor->AddInstanceComponent(Mesh);
		Mesh->RegisterComponent();
		return Mesh;
	}

	void AddTestParts(AActor* Actor)
	{
		AddPart(Actor, Leaf, LeafClosed());
		AddPart(Actor, Sash, SashClosed());
		AddPart(Actor, Frame, FTransform::Identity);
	}

	UActorComponent* AddComponent(AActor* Actor, UClass* ComponentClass, FName Name)
	{
		UActorComponent* Comp = NewObject<UActorComponent>(Actor, ComponentClass, Name);
		Actor->AddInstanceComponent(Comp);
		Comp->RegisterComponent();
		return Comp;
	}

	FLevelBuilderOpeningSpec MakeSpec(bool bWithMissing)
	{
		FLevelBuilderOpeningSpec Spec;
		Spec.Id = TEXT("BP_ContractTest");
		Spec.Kind = ELevelBuilderOpeningKind::Door;

		FLevelBuilderPartSpec LeafPart;
		LeafPart.ComponentName = Leaf;
		LeafPart.Role = ELevelBuilderPartRole::Leaf;
		LeafPart.Motion.Type = ELevelBuilderMotionType::Rotate;
		LeafPart.Motion.Axis = FVector::UpVector;
		LeafPart.Motion.OpenAngleDeg = 90.f;
		Spec.Parts.Add(LeafPart);

		FLevelBuilderPartSpec SashPart;
		SashPart.ComponentName = Sash;
		SashPart.Role = ELevelBuilderPartRole::Sash;
		SashPart.Motion.Type = ELevelBuilderMotionType::Slide;
		SashPart.Motion.OpenOffsetCm = FVector(30, 0, 0);
		Spec.Parts.Add(SashPart);

		FLevelBuilderPartSpec FramePart;
		FramePart.ComponentName = Frame;
		FramePart.Role = ELevelBuilderPartRole::Frame;
		Spec.Parts.Add(FramePart);

		if (bWithMissing)
		{
			FLevelBuilderPartSpec Gone = LeafPart;
			Gone.ComponentName = Missing;
			Spec.Parts.Add(Gone);
		}
		return Spec;
	}
}
