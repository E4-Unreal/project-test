#include "LevelBuilderRuntimeLibrary.h"

#include "Components/SceneComponent.h"
#include "GameFramework/Actor.h"
#include "UObject/Script.h"

UObject* ULevelBuilderRuntimeLibrary::FindOpening(AActor* Actor)
{
	if (!IsValid(Actor))
	{
		return nullptr;
	}
	if (Actor->Implements<ULevelBuilderOpening>())
	{
		return Actor;
	}
	for (UActorComponent* Comp : Actor->GetComponents())
	{
		if (IsValid(Comp) && Comp->Implements<ULevelBuilderOpening>())
		{
			return Comp;
		}
	}
	return nullptr;
}

bool ULevelBuilderRuntimeLibrary::SetActorOpenAmount(AActor* Actor, float Alpha, bool bInstant)
{
	UObject* Impl = FindOpening(Actor);
	if (!Impl)
	{
		return false;
	}
	// 블루프린트로 구현한 액터가 에디터 월드(검사·촬영)에서도 실행되게 한다
	FEditorScriptExecutionGuard ScriptGuard;
	ILevelBuilderOpening::Execute_SetOpenAmount(Impl, Alpha, bInstant);
	return true;
}

float ULevelBuilderRuntimeLibrary::GetActorOpenAmount(AActor* Actor)
{
	UObject* Impl = FindOpening(Actor);
	if (!Impl)
	{
		return -1.f;
	}
	FEditorScriptExecutionGuard ScriptGuard;
	return ILevelBuilderOpening::Execute_GetOpenAmount(Impl);
}

bool ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(AActor* Actor, FName Part, float Alpha, bool bInstant)
{
	UObject* Impl = FindOpening(Actor);
	if (!Impl)
	{
		return false;
	}
	FEditorScriptExecutionGuard ScriptGuard;
	ILevelBuilderOpening::Execute_SetPartOpenAmount(Impl, Part, Alpha, bInstant);
	return true;
}

float ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(AActor* Actor, FName Part)
{
	UObject* Impl = FindOpening(Actor);
	if (!Impl)
	{
		return -1.f;
	}
	FEditorScriptExecutionGuard ScriptGuard;
	return ILevelBuilderOpening::Execute_GetPartOpenAmount(Impl, Part);
}

bool ULevelBuilderRuntimeLibrary::GetActorOpeningSpec(AActor* Actor, FLevelBuilderOpeningSpec& OutSpec)
{
	OutSpec = FLevelBuilderOpeningSpec();
	UObject* Impl = FindOpening(Actor);
	if (!Impl)
	{
		return false;
	}
	FEditorScriptExecutionGuard ScriptGuard;
	OutSpec = ILevelBuilderOpening::Execute_GetOpeningSpec(Impl);
	return true;
}

USceneComponent* ULevelBuilderRuntimeLibrary::FindPartComponent(AActor* Actor, FName Name)
{
	if (!IsValid(Actor) || Name.IsNone())
	{
		return nullptr;
	}
	for (UActorComponent* Comp : Actor->GetComponents())
	{
		USceneComponent* Scene = Cast<USceneComponent>(Comp);
		if (IsValid(Scene) && Scene->GetFName() == Name)
		{
			return Scene;
		}
	}
	return nullptr;
}

FTransform ULevelBuilderRuntimeLibrary::EvaluateMotion(const FLevelBuilderMotion& Motion, const FTransform& Closed, float Alpha)
{
	return Motion.Evaluate(Closed, Alpha);
}
