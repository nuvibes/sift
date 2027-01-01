export const PHONE_WIDTH =
	'(max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)';

export const DESK_WIDTH =
	'(min-width: 768px) and (not ((pointer: coarse) and (max-height: 500px) and (max-width: 1023px)))';

export const SIDEWAYS_PHONE =
	'(pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px)';

class PhoneWidth {
	yes = $state(false);
	sideways = $state(false);

	constructor() {
		if (typeof matchMedia !== 'function') return;
		const media = matchMedia(PHONE_WIDTH);
		this.yes = media.matches;
		media.addEventListener('change', (event) => (this.yes = event.matches));
		const side = matchMedia(SIDEWAYS_PHONE);
		this.sideways = side.matches;
		side.addEventListener('change', (event) => (this.sideways = event.matches));
	}
}

export const phoneWidth = new PhoneWidth();
