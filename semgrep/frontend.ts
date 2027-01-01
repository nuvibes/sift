function aTest(input: HTMLInputElement, finger: PointerEventInit) {
	// ruleid: sift-a-delegated-event-bubbles
	input.dispatchEvent(new Event('input'));
	// ruleid: sift-a-delegated-event-bubbles
	input.dispatchEvent(new PointerEvent('pointerdown', { clientX: 4 }));
	// ok: sift-a-delegated-event-bubbles
	input.dispatchEvent(new Event('input', { bubbles: true }));
	// ok: sift-a-delegated-event-bubbles
	input.dispatchEvent(new PointerEvent('pointerdown', { ...finger, clientX: 4 }));
	// ok: sift-a-delegated-event-bubbles
	input.dispatchEvent(new PointerEvent('pointerenter'));
	// ok: sift-a-delegated-event-bubbles
	window.dispatchEvent(new PointerEvent('pointerup'));
}
