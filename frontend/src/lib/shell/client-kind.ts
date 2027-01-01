import { PHONE_WIDTH } from '../components/common/phone-width.svelte';

type ClientKind = 'app' | 'computer' | 'phone' | 'tablet' | 'remote';

export const CLIENT_HEADER = 'sift-client';

let kind: ClientKind | null = null;

export function clientKind(): ClientKind {
	return kind ?? firstReading();
}

function firstReading(): ClientKind {
	if (typeof window === 'undefined') return 'computer';
	const shell = (window as { sift?: { isDesktop?: boolean } }).sift;
	const query = (media: string) => typeof matchMedia === 'function' && matchMedia(media).matches;
	return kindOf({
		desktop: shell?.isDesktop === true,
		route: window.location.pathname === '/remote' ? '/remote' : null,
		phone: query(PHONE_WIDTH),
		touchOnly: query('(pointer: coarse)') && !query('(any-pointer: fine)')
	});
}

export function setClientKind(next: ClientKind): void {
	kind = next;
}

export interface Window {
	desktop: boolean;
	route: string | null;
	phone: boolean;
	touchOnly: boolean;
}

export function kindOf(window: Window): ClientKind {
	if (window.route === '/remote') return 'remote';
	if (window.desktop) return 'app';
	if (window.phone) return 'phone';
	if (window.touchOnly) return 'tablet';
	return 'computer';
}
