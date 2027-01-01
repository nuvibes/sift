import { getContext, setContext } from 'svelte';

import type { ButtonSize } from './Button.svelte';

const PRESS_SIZE = Symbol('press size');

type GivenSize = ButtonSize | undefined | (() => ButtonSize | undefined);

export function givePressSize(size: GivenSize): void {
	setContext(PRESS_SIZE, size);
}

export function pressSize(): GivenSize {
	return getContext<GivenSize>(PRESS_SIZE);
}

export function pressSizeFor(given: GivenSize): ButtonSize {
	return (typeof given === 'function' ? given() : given) === 'small' ? 'small' : 'medium';
}
