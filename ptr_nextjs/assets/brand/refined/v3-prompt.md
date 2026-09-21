# 중간 비율 시안 v3

v1과 v2 사이의 심볼 비율을 목표로 내장 image_gen으로 편집했다.
최종 결과의 철자와 상대 크기를 육안 확인했다. 파일: `porturun-lockup-v3.png`.

## 첫 조정 프롬프트

Precise-object-edit. Edit attached porturun logo v2 to find moderate optical balance. Keep wordmark EXACTLY unchanged in size and letterforms, spelling porturun. Enlarge only the two-color chain symbol uniformly by 27% compared to this input. In this input symbol is about 180 pixels high and full wordmark including p descender is about 237 pixels high on 2172x724 canvas. Target symbol height 228 pixels, almost the full wordmark height, and width about 268 pixels. Symbol must be intermediate sized, neither tiny nor oversized. Keep symbol-to-p clear horizontal gap about 75 pixels. Align symbol optical center vertically with the visual text center, about y=368 on source canvas. Recenter combined lockup horizontally with generous balanced exterior margins. Preserve exact chain identity, dark lower-left link and lime upper-right link, diagonal angle, rounded terminals, wordmark color and typography. True transparent background. Smooth crisp edges and flat colors. One final horizontal logo asset only, no annotations or labels.

## 최종 보정 프롬프트

Precise-object-edit: subtle final optical correction of attached logo. The symbol is still a little too large. Shrink ONLY the two-color chain symbol by 12 percent uniformly, keeping its current center. Absolutely preserve wordmark unchanged in size, location, typography, exact text porturun. Current symbol height is around 285 source pixels, reduce to 250 source pixels; wordmark full height is around 260 source pixels. Thus symbol becomes very slightly shorter than wordmark including p descender. Keep spacing naturally increased by this small reduction. Do not enlarge or rescale whole composition. Keep canvas 2172x724 and transparent background. Preserve colors and shapes, no added text. One final logo.
