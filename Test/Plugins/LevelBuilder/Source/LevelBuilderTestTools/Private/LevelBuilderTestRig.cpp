#include "LevelBuilderTestRig.h"

#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "GameFramework/Actor.h"

namespace LevelBuilderTestRig
{
	const FName SwingPanel(TEXT("TestSwingPanel"));
	const FName SlidePanel(TEXT("TestSlidePanel"));
	const FName Missing(TEXT("TestMissing"));
	const FName Frame(TEXT("TestFrame"));

	FTransform SwingPanelClosed()
	{
		return FTransform(FRotator::ZeroRotator, FVector(10, 0, 0));
	}

	FTransform SlidePanelClosed()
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
		AddPart(Actor, SwingPanel, SwingPanelClosed());
		AddPart(Actor, SlidePanel, SlidePanelClosed());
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

		FLevelBuilderPartSpec SwingPart;
		SwingPart.ComponentName = SwingPanel;
		SwingPart.Role = ELevelBuilderPartRole::Panel;
		SwingPart.Motion.Type = ELevelBuilderMotionType::Rotate;
		SwingPart.Motion.Axis = FVector::UpVector;
		SwingPart.Motion.OpenAngleDeg = 90.f;
		Spec.Parts.Add(SwingPart);

		FLevelBuilderPartSpec SlidePart;
		SlidePart.ComponentName = SlidePanel;
		SlidePart.Role = ELevelBuilderPartRole::Panel;
		SlidePart.Motion.Type = ELevelBuilderMotionType::Slide;
		SlidePart.Motion.OpenOffsetCm = FVector(30, 0, 0);
		Spec.Parts.Add(SlidePart);

		FLevelBuilderPartSpec FramePart;
		FramePart.ComponentName = Frame;
		FramePart.Role = ELevelBuilderPartRole::Frame;
		Spec.Parts.Add(FramePart);

		if (bWithMissing)
		{
			FLevelBuilderPartSpec Gone = SwingPart;
			Gone.ComponentName = Missing;
			Spec.Parts.Add(Gone);
		}
		return Spec;
	}
}
