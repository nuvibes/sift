import { mkdirSync, realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

export const SLOT = Number(process.env.TEST_PARALLEL_INDEX ?? 0);

export const FIRST_PORT = 5399;

export const PORTS_EACH = 2;

export const portOf = (slot: number): number => FIRST_PORT + slot * PORTS_EACH;

export const HOST = '127.0.0.1';
export const PORT = portOf(SLOT);
export const ORIGIN = `http://${HOST}:${PORT}`;

// quirk: Windows can hand out its temporary folder by a short name such as NAME~1
function mediaRoot(): string {
	const base = process.env.SIFT_DATA_DIR || tmpdir();
	mkdirSync(base, { recursive: true });
	return join(realpathSync.native(base), 'sift-e2e-media');
}

export const mediaNameOf = (slot: number): string => `media-${slot}`;

export const mediaOf = (slot: number): string => join(mediaRoot(), mediaNameOf(slot));

export const MEDIA_NAME = mediaNameOf(SLOT);
export const MEDIA = mediaOf(SLOT);
