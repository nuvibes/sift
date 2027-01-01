/* SPDX-License-Identifier: AGPL-3.0-or-later */
// quirk: A page served over plain http has no ImageDecoder

let known: boolean | null | undefined;
let asking: Promise<boolean | null> | null = null;

export function drawsHeicNow(): boolean | null | undefined {
	return known;
}

export function drawsHeic(): Promise<boolean | null> {
	asking ??= (async () => {
		const decoder = globalThis.ImageDecoder;
		let answer: boolean | null = null;
		if (decoder !== undefined && typeof decoder.isTypeSupported === 'function') {
			try {
				answer = await decoder.isTypeSupported('image/heic');
			} catch {
				answer = null;
			}
		}
		answer ??= await drawsSample();
		known = answer;
		return answer;
	})();
	return asking;
}

const SAMPLE = [
	'AAAAHGZ0eXBoZWljAAAAAG1pZjFoZWljbWlhZgAAAXxtZXRhAAAAAAAAACFoZGxyAAAAAAAAAABwaWN0AAAAAAAA',
	'AAAAAAAAAAAAACJpbG9jAAAAAERAAAEAAQAAAAABoAABAAAAAAAAACYAAAAjaWluZgAAAAAAAQAAABVpbmZlAgAA',
	'AAABAABodmMxAAAAAA5waXRtAAAAAAABAAAA/GlwcnAAAADcaXBjbwAAAHVodmNDAQNwAAAAAAAAAAAAHvAA/P34',
	'+AAADwNgAAEAGEABDAH//wNwAAADAJAAAAMAAAMAHroCQGEAAQApQgEBA3AAAAMAkAAAAwAAAwAeoCCBBZbqrprm',
	'4CGgwIAAAAyAAAADAIRiAAEABkQBwXPBiQAAABNjb2xybmNseAABAA0ABoAAAAAUaXNwZQAAAAAAAABAAAAAQAAA',
	'AChjbGFwAAAACAAAAAEAAAAIAAAAAf///8gAAAAC////yAAAAAIAAAAQcGl4aQAAAAADCAgIAAAAGGlwbWEAAAAA',
	'AAAAAQABBYECAwWEAAAALm1kYXQAAAAiKAGvBBITTOD46cJoP9Kn+SZV668n7asr40mfd7EYkqn/oA=='
].join('');

const SAMPLE_WAIT_MS = 2000;

function drawsSample(): Promise<boolean | null> {
	if (typeof Image === 'undefined') return Promise.resolve(null);
	return new Promise((settle) => {
		const picture = new Image();
		const waited = setTimeout(() => settle(null), SAMPLE_WAIT_MS);
		const end = (answer: boolean) => {
			clearTimeout(waited);
			settle(answer);
		};
		picture.onload = () => end(picture.naturalWidth > 0);
		picture.onerror = () => end(false);
		picture.src = `data:image/heic;base64,${SAMPLE}`;
	});
}

export function forgetHeic(): void {
	known = undefined;
	asking = null;
}
