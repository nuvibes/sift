import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	capabilities,
	capabilitiesWithout,
	forget,
	played,
	playsHlsNatively,
	refused
} from './capabilities';

function pretendBrowser(options: {
	canPlayType?: (type: string) => string;
	isTypeSupported?: ((type: string) => boolean) | null;
}) {
	const element = {
		canPlayType: options.canPlayType ?? (() => '')
	} as unknown as HTMLVideoElement;

	vi.spyOn(document, 'createElement').mockReturnValue(element as unknown as HTMLElement);

	if (options.isTypeSupported === null) {
		vi.stubGlobal('MediaSource', undefined);
	} else {
		vi.stubGlobal('MediaSource', { isTypeSupported: options.isTypeSupported ?? (() => false) });
	}
}

afterEach(() => {
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	forget();
});

describe('what this browser can decode', () => {
	it('reports the codecs the media stack says it supports', () => {
		pretendBrowser({
			isTypeSupported: (type) => type.includes('avc1') || type.includes('av01')
		});

		const found = capabilities();

		expect(found.video_codecs).toContain('h264');
		expect(found.video_codecs).toContain('av1');
		expect(found.video_codecs).not.toContain('hevc');
	});

	it('finds AV1, which is the whole point of asking', () => {
		pretendBrowser({ isTypeSupported: (type) => type.includes('av01') });

		expect(capabilities().video_codecs).toEqual(['av1']);
	});

	it('accepts a codec under any of the spellings browsers disagree about', () => {
		pretendBrowser({ isTypeSupported: (type) => type.includes('hev1') });

		expect(capabilities().video_codecs).toContain('hevc');
	});

	it('asks the ten-bit question separately, because the browser answers it separately', () => {
		pretendBrowser({ isTypeSupported: (type) => type.includes('hvc1.1.6') });
		expect(capabilities().video_codecs).toContain('hevc');
		expect(capabilities().video_codecs_10bit).toEqual([]);
		forget();
		pretendBrowser({
			isTypeSupported: (type) => type.includes('hvc1.1.6') || type.includes('hvc1.2.4')
		});
		expect(capabilities().video_codecs_10bit).toEqual(['hevc']);
	});

	it('can be reported without a codec the browser then failed on, at both depths', () => {
		pretendBrowser({
			isTypeSupported: (type) =>
				type.includes('avc1.64') || type.includes('hvc1.1.6') || type.includes('hvc1.2.4')
		});
		const without = capabilitiesWithout('HEVC');
		expect(without.video_codecs).toEqual(['h264']);
		expect(without.video_codecs_10bit).toEqual([]);
		expect(capabilitiesWithout(null).video_codecs).toContain('hevc');
	});

	it('never lists the same codec twice', () => {
		pretendBrowser({ isTypeSupported: () => true });

		const found = capabilities().video_codecs;
		expect(new Set(found).size).toBe(found.length);
	});
});

describe('reading a hedged answer', () => {
	it('treats "probably" as yes', () => {
		pretendBrowser({
			isTypeSupported: null,
			canPlayType: (type) => (type.includes('avc1') ? 'probably' : '')
		});

		expect(capabilities().video_codecs).toContain('h264');
	});

	it('treats "maybe" as no', () => {
		pretendBrowser({ isTypeSupported: null, canPlayType: () => 'maybe' });

		expect(capabilities().video_codecs).toEqual([]);
	});

	it('survives a media stack that throws instead of answering', () => {
		pretendBrowser({
			isTypeSupported: (type) => {
				if (type.includes('hvc1')) throw new Error('nope');
				return type.includes('avc1');
			}
		});

		expect(capabilities().video_codecs).toContain('h264');
	});

	it('survives canPlayType throwing too', () => {
		pretendBrowser({
			isTypeSupported: null,
			canPlayType: () => {
				throw new Error('nope');
			}
		});

		expect(capabilities().video_codecs).toEqual([]);
	});
});

describe('containers', () => {
	it('reports mp4 and mov together, because they are the same box', () => {
		pretendBrowser({ isTypeSupported: (type) => type.startsWith('video/mp4') });

		const found = capabilities().containers;
		expect(found).toContain('mp4');
		expect(found).toContain('mov');
	});

	it('detects mp4 on a browser with no Media Source Extensions', () => {
		pretendBrowser({
			isTypeSupported: null,
			canPlayType: (type) => (type.includes('avc1') ? 'probably' : 'maybe')
		});

		const found = capabilities().containers;
		expect(found).toContain('mp4');
		expect(found).toContain('mov');
	});

	it('does not report a box the browser can play nothing in', () => {
		pretendBrowser({ isTypeSupported: (type) => type.includes('avc1') });

		expect(capabilities().containers).not.toContain('webm');
	});

	it('never reports Matroska, which no browser demuxes', () => {
		pretendBrowser({ isTypeSupported: () => true });

		expect(capabilities().containers).not.toContain('mkv');
	});
});

describe('caching the answer', () => {
	it('asks the browser once', () => {
		const probe = vi.fn(() => true);
		pretendBrowser({ isTypeSupported: probe });

		capabilities();
		const after = probe.mock.calls.length;
		capabilities();

		expect(probe.mock.calls.length).toBe(after);
	});
});

describe('native HLS', () => {
	it('is detected where the browser plays a playlist itself', () => {
		pretendBrowser({
			isTypeSupported: null,
			canPlayType: (type) => (type.includes('mpegurl') ? 'probably' : '')
		});

		expect(playsHlsNatively()).toBe(true);
	});

	it('is left to hls.js wherever Media Source Extensions exist, whatever the element says', () => {
		pretendBrowser({
			isTypeSupported: () => true,
			canPlayType: (type) => (type.includes('mpegurl') ? 'maybe' : '')
		});

		expect(playsHlsNatively()).toBe(false);
	});

	it('is not claimed where the browser says nothing', () => {
		pretendBrowser({ isTypeSupported: null, canPlayType: () => '' });

		expect(playsHlsNatively()).toBe(false);
	});

	it('is not claimed when asking throws', () => {
		pretendBrowser({
			isTypeSupported: null,
			canPlayType: () => {
				throw new Error('nope');
			}
		});

		expect(playsHlsNatively()).toBe(false);
	});
});

describe('a codec the browser only guesses at', () => {
	const guessing = (type: string) =>
		type.includes('hvc1') || type.includes('av01') || type.includes('avc1') ? 'maybe' : '';

	afterEach(() => localStorage.clear());

	it('is reported as maybe and planned as no', () => {
		pretendBrowser({ canPlayType: guessing });

		const found = capabilities();

		expect(found.video_codecs).toEqual([]);
		expect(found.video_codecs_maybe).toEqual(['h264', 'hevc', 'av1']);
	});

	it('is a yes for HEVC once this window has played one, at the depth it played', () => {
		pretendBrowser({ canPlayType: guessing });
		played('hevc', 8);

		const found = capabilities();

		expect(found.video_codecs).toEqual(['hevc']);
		expect(found.video_codecs_10bit).toEqual([]);
		expect(found.video_codecs_maybe).toEqual(['h264', 'av1']);
	});

	it('leaves H.264 as the browser says, whatever has played', () => {
		pretendBrowser({ canPlayType: guessing });
		played('h264', 8);

		expect(capabilities().video_codecs).toEqual([]);
		expect(localStorage.getItem('sift.played-codecs')).toBeNull();
	});

	it('goes back to maybe when a file of it is refused', () => {
		pretendBrowser({ canPlayType: guessing });
		played('av1', 10);
		expect(capabilities().video_codecs_10bit).toEqual(['av1']);

		refused('AV1');

		expect(capabilities().video_codecs).toEqual([]);
		expect(capabilities().video_codecs_10bit).toEqual([]);
	});

	it('survives storage that cannot be read', () => {
		pretendBrowser({ canPlayType: guessing });
		localStorage.setItem('sift.played-codecs', '{not json');

		expect(capabilities().video_codecs).toEqual([]);
	});
});
