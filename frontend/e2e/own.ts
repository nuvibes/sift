import { mkdirSync, realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

/*
 * What is this worker's own. Each worker runs against a Sift of its own (`playwright.config.ts`
 * starts one for every worker, `serve.mjs` gives each its port and folders), so two tests running
 * at the same moment never write one library or one account's settings.
 *
 * The slot is Playwright's: 0 up to the number of workers less one, kept by the worker that
 * replaces one stopped by a failure. A file read outside a worker (the config) is slot 0.
 */
export const SLOT = Number(process.env.TEST_PARALLEL_INDEX ?? 0);

/** The first worker's port; `serve.mjs` counts up from the same number. */
export const FIRST_PORT = 5399;

/** A Sift listens on its port and on the one after, for requests from outside. */
export const PORTS_EACH = 2;

export const portOf = (slot: number): number => FIRST_PORT + slot * PORTS_EACH;

export const HOST = '127.0.0.1';
export const PORT = portOf(SLOT);
export const ORIGIN = `http://${HOST}:${PORT}`;

/*
 * Where the media areas are: inside the folder the run names for its data when it names one,
 * inside the system's temporary folder otherwise, and never inside the checkout. Its long name
 * is taken here, once: Windows can hand out a temporary folder by its short name (`NAME~1`),
 * Sift shows a folder by its long one, and the tests look for the path they were given.
 */
function mediaRoot(): string {
	const base = process.env.SIFT_DATA_DIR || tmpdir();
	mkdirSync(base, { recursive: true });
	return join(realpathSync.native(base), 'sift-e2e-media');
}

export const mediaNameOf = (slot: number): string => `media-${slot}`;

/** A worker's media area on disk. `playwright.config.ts` hands it to that worker's server. */
export const mediaOf = (slot: number): string => join(mediaRoot(), mediaNameOf(slot));

/** The folder the picker shows for this worker's media area, and where it is on disk. */
export const MEDIA_NAME = mediaNameOf(SLOT);
export const MEDIA = mediaOf(SLOT);
