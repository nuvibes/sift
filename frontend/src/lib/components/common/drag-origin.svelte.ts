// quirk: A browser fills any drag of a picture or a link with text/uri-list by itself

let inside = false;

// quirk: A dragstart that was prevented is never followed by a dragend
function began(event: DragEvent): void {
	if (event.defaultPrevented) return;
	inside = true;
}

// quirk: A drop handled in the page can be a drag's last event, with no dragend after it
function ended(): void {
	inside = false;
}

if (typeof window !== 'undefined') {
	window.addEventListener('dragstart', began);
	window.addEventListener('dragend', ended);
	window.addEventListener('drop', ended);
}

export function dragBeganInside(): boolean {
	return inside;
}

export function forgetDragOrigin(): void {
	inside = false;
}
