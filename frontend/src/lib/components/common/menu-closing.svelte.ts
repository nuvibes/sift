// quirk: The menu library keeps a closed menu drawn until its animations end, but answers no Escape for it

export interface ClosingMenu {
	changed(open: boolean): void;
	complete(open: boolean): void;
	readonly closing: boolean;
}

export function escapeWhileClosing(): ClosingMenu {
	let closing = $state(false);

	function answer(event: KeyboardEvent): void {
		if (closing && event.key === 'Escape') event.preventDefault();
	}

	$effect(() => {
		document.addEventListener('keydown', answer);
		return () => document.removeEventListener('keydown', answer);
	});

	return {
		changed(open) {
			closing = !open;
		},
		complete(open) {
			if (!open) closing = false;
		},
		get closing() {
			return closing;
		}
	};
}
