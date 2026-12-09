#pragma once

#include "CoreMinimal.h"
#include "LevelBuilderOpeningContract.h"

class AActor;
class UActorComponent;
class USceneComponent;
class UStaticMeshComponent;

/**
 * 테스트 장치: 액터에 이름 있는 부품 메시 셋(TestSwingPanel·TestSlidePanel·고정 TestFrame)과 시험 명세를 붙인다.
 * 기본 컴포넌트·대역·게임 구현 모두 같은 장치로 검사한다(계약 검사, 런타임 테스트).
 */
namespace LevelBuilderTestRig
{
	extern LEVELBUILDERTESTTOOLS_API const FName SwingPanel;
	extern LEVELBUILDERTESTTOOLS_API const FName SlidePanel;
	extern LEVELBUILDERTESTTOOLS_API const FName Missing;
	/** 움직이지 않는 부품(Motion None) */
	extern LEVELBUILDERTESTTOOLS_API const FName Frame;

	/** TestSwingPanel 닫힘: (10,0,0), TestSlidePanel 닫힘: (0,20,100) yaw 90 */
	LEVELBUILDERTESTTOOLS_API FTransform SwingPanelClosed();
	LEVELBUILDERTESTTOOLS_API FTransform SlidePanelClosed();

	/** 루트가 없으면 SceneComponent 루트를 만든다 */
	LEVELBUILDERTESTTOOLS_API USceneComponent* EnsureRoot(AActor* Actor);

	/** 루트 아래 Movable 메시 부품(메시 에셋 없음)을 단다 */
	LEVELBUILDERTESTTOOLS_API UStaticMeshComponent* AddPart(AActor* Actor, FName Name, const FTransform& Relative);

	/** TestSwingPanel·TestSlidePanel·TestFrame(원점) 을 단다 */
	LEVELBUILDERTESTTOOLS_API void AddTestParts(AActor* Actor);

	/** 실행 중에 컴포넌트를 붙이고 등록한다 */
	LEVELBUILDERTESTTOOLS_API UActorComponent* AddComponent(AActor* Actor, UClass* ComponentClass, FName Name);

	/**
	 * 시험 명세: Parts[0] TestSwingPanel 는 Rotate Z +90°, Parts[1] TestSlidePanel 는 Slide X 30 cm, Parts[2] TestFrame 은 None.
	 * bWithMissing 이면 액터에 없는 부품 TestMissing(Rotate)도 넣는다.
	 */
	LEVELBUILDERTESTTOOLS_API FLevelBuilderOpeningSpec MakeSpec(bool bWithMissing = false);
}
