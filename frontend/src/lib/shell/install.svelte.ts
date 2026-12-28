/*
 * The browser's offer to install Sift, kept so that Sift can make it. A browser hands it over once,
 * soon after the page loads, and only where the site can be installed and isn't yet; the desktop
 * app and an address without https never get one.
 */

/** The event Chromium sends, which the DOM's own types do not name. */
interface InstallOffer extends Event {
	prompt: () => Promise<unknown>;
}

const STANDALONE = '(display-mode: standalone)';

function standsAlone(): boolean {
	return typeof matchMedia === 'function' && matchMedia(STANDALONE).matches;
}

class Install {
	#offer = $state.raw<InstallOffer | null>(null);

	/** Whether there is an offer to make: one was given, and this is not already the installed app. */
	get offered(): boolean {
		return this.#offer !== null && !standsAlone();
	}

	/** Start listening, answering with the way to stop. */
	watch(): () => void {
		const keep = (event: Event) => {
			// Kept from the browser's own strip over the foot of the page: More makes the offer.
			event.preventDefault();
			this.#offer = event as InstallOffer;
		};
		const drop = () => (this.#offer = null);
		window.addEventListener('beforeinstallprompt', keep);
		window.addEventListener('appinstalled', drop);
		return () => {
			window.removeEventListener('beforeinstallprompt', keep);
			window.removeEventListener('appinstalled', drop);
			drop();
		};
	}

	/** Ask, once: an offer is good for one question, and the browser sends another if it is refused. */
	async ask(): Promise<void> {
		const offer = this.#offer;
		if (offer === null) return;
		this.#offer = null;
		try {
			await offer.prompt();
		} catch {
			// The browser took the offer back: there is nothing to install from here.
		}
	}
}

export const install = new Install();
