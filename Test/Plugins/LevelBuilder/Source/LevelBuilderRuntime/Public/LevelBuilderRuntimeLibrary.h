#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "LevelBuilderOpeningContract.h"
#include "LevelBuilderRuntimeLibrary.generated.h"

class USceneComponent;

/**
 * 상태 없는 도우미. 액터만 알면 계약 구현체를 찾아 부른다(Python·시퀀서·테스트용).
 * 구현이 액터든 컴포넌트든, C++ 이든 블루프린트든 같은 길로 부른다.
 */
UCLASS()
class LEVELBUILDERRUNTIME_API ULevelBuilderRuntimeLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	/** 액터가 계약을 구현했으면 액터를, 아니면 구현한 첫 컴포넌트를 돌려준다. 없으면 nullptr */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	static UObject* FindOpening(AActor* Actor);

	/**
	 * 액터의 구현체에 SetOpenAmount 를 부른다. 구현체가 없으면 false.
	 * 에디터 월드에서도 블루프린트 구현이 실행되도록 스크립트 실행을 허용한 채 부른다.
	 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	static bool SetActorOpenAmount(AActor* Actor, float Alpha, bool bInstant);

	/** 액터의 구현체가 알려 주는 열린 정도. 구현체가 없으면 -1 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	static float GetActorOpenAmount(AActor* Actor);

	/** 액터의 구현체에 SetPartOpenAmount(그 부품만) 를 부른다. 구현체가 없으면 false */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	static bool SetActorPartOpenAmount(AActor* Actor, FName Part, float Alpha, bool bInstant);

	/** 액터의 구현체가 알려 주는 부품 하나의 열린 정도. 구현체가 없거나 명세에 없는 부품이면 -1 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	static float GetActorPartOpenAmount(AActor* Actor, FName Part);

	/** 액터 구현체의 명세. 구현체가 없으면 false 와 빈 명세 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	static bool GetActorOpeningSpec(AActor* Actor, FLevelBuilderOpeningSpec& OutSpec);

	/** 이름이 같은 SceneComponent. 없으면 nullptr */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	static USceneComponent* FindPartComponent(AActor* Actor, FName Name);

	/** FLevelBuilderMotion::Evaluate 의 블루프린트·Python 창구 */
	UFUNCTION(BlueprintPure, Category = "LevelBuilder")
	static FTransform EvaluateMotion(const FLevelBuilderMotion& Motion, const FTransform& Closed, float Alpha);
};
