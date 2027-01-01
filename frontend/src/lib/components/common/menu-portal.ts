// quirk: A fullscreen browser paints only the fullscreen element's subtree, so a layer in body is not drawn
import { getContext, setContext } from 'svelte';

const WHAT_THE_MENU_SAYS = Symbol('sift:menu');

interface MenuSays {
	where: () => Element | null | undefined;
	whenClosed?: (then: () => void) => void;
	close: () => void;
}

export function ownsTheMenu(says: MenuSays): void {
	setContext(WHAT_THE_MENU_SAYS, says);
}

export function theMenu(): MenuSays {
	return (
		getContext<MenuSays | undefined>(WHAT_THE_MENU_SAYS) ?? {
			where: () => null,
			close: () => {}
		}
	);
}
