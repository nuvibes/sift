import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { existsSync } from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

const fake = vi.hoisted(() => ({
	renameCode: null as string | null,
	renameRefused: null as ((from: string, to: string) => boolean) | null,
	readdirCode: null as string | null,
	readdirFailsOn: 'other-drive',
	refuseWrites: false,
	vanishing: null as string | null,
	truncateCopyOf: null as string | null,
	goneOnceCopied: null as string | null,
	heldOpen: null as string | null,
	copied: [] as string[]
}));

vi.mock('node:fs/promises', async (importOriginal) => {
	const actual = await importOriginal<typeof import('node:fs/promises')>();
	return {
		...actual,
		default: actual,
		async rename(from: string, to: string) {
			const refused = fake.renameRefused?.(from, to) ?? true;
			if (fake.renameCode === null || !refused) return actual.rename(from, to);
			const error = new Error('rename refused') as NodeJS.ErrnoException;
			error.code = fake.renameCode;
			throw error;
		},
		async readdir(where: string, options?: unknown) {
			if (fake.readdirCode !== null && where.includes(fake.readdirFailsOn)) {
				const error = new Error('readdir refused') as NodeJS.ErrnoException;
				error.code = fake.readdirCode;
				throw error;
			}
			if (where === fake.goneOnceCopied && fake.copied.length > 0) {
				throw new Error('the drive was unplugged');
			}
			return actual.readdir(where, options as never);
		},
		async rm(where: string, options?: unknown) {
			if (where === fake.heldOpen) throw new Error('a program has it open');
			return actual.rm(where, options as never);
		},
		async writeFile(where: string, what: string) {
			if (fake.refuseWrites) throw new Error('read-only');
			return actual.writeFile(where, what);
		},
		async stat(where: string) {
			if (fake.vanishing !== null && where.endsWith(fake.vanishing)) {
				const error = new Error('gone') as NodeJS.ErrnoException;
				error.code = 'ENOENT';
				throw error;
			}
			return actual.stat(where);
		},
		async copyFile(from: string, to: string) {
			fake.copied.push(from);
			if (fake.truncateCopyOf !== null && from.endsWith(fake.truncateCopyOf)) {
				return actual.writeFile(to, 'short');
			}
			return actual.copyFile(from, to);
		}
	};
});

const fs = await vi.importActual<typeof import('node:fs/promises')>('node:fs/promises');
const { describe: describeStorage, move, refuse, sizeOf } = await import('./storage');

let root: string;
let current: { dataDir: string; cacheDir: string };

beforeEach(async () => {
	fake.renameCode = 'EXDEV';
	fake.renameRefused = null;
	fake.truncateCopyOf = null;
	fake.readdirCode = null;
	fake.readdirFailsOn = 'other-drive';
	fake.refuseWrites = false;
	fake.vanishing = null;
	fake.goneOnceCopied = null;
	fake.copied.length = 0;
	root = await fs.mkdtemp(path.join(os.tmpdir(), 'sift-xdev-'));
	current = {
		dataDir: path.join(root, 'live', 'data'),
		cacheDir: path.join(root, 'live', 'cache')
	};
	await fs.mkdir(path.join(current.dataDir, 'quarantine'), { recursive: true });
	await fs.mkdir(current.cacheDir, { recursive: true });
	await fs.writeFile(path.join(current.dataDir, 'sift.sqlite3'), 'x'.repeat(500));
	await fs.writeFile(path.join(current.dataDir, 'quarantine', 'bad.mp4'), 'y'.repeat(50));
	await fs.writeFile(path.join(current.cacheDir, 'thumb.jpg'), 'z'.repeat(100));
});

afterEach(async () => {
	await fs.rm(root, { recursive: true, force: true });
	vi.clearAllMocks();
});

async function emptyFolder(name: string): Promise<string> {
	const made = path.join(root, name);
	await fs.mkdir(made, { recursive: true });
	return made;
}

async function there(where: string): Promise<boolean> {
	return fs
		.stat(where)
		.then(() => true)
		.catch(() => false);
}

describe('a move to another drive', () => {
	it(
		'copies both folders, keeps what is inside them, and takes the old ones away',
		{ timeout: 30_000 },
		async () => {
			const target = await emptyFolder('other-drive');

			const outcome = await move(current, target);

			expect(outcome).toMatchObject({ ok: true, renamed: false });
			expect(await there(path.join(target, 'data', 'sift.sqlite3'))).toBe(true);
			expect(await there(path.join(target, 'data', 'quarantine', 'bad.mp4'))).toBe(true);
			expect(await there(path.join(target, 'cache', 'thumb.jpg'))).toBe(true);
			expect(await there(current.dataDir)).toBe(false);
			expect(await there(current.cacheDir)).toBe(false);
		}
	);

	it('names an old folder it could not delete', { timeout: 30_000 }, async () => {
		const target = await emptyFolder('other-drive');
		fake.heldOpen = current.dataDir;

		const outcome = await move(current, target);
		fake.heldOpen = null;

		expect(outcome).toMatchObject({ ok: true, left: [current.dataDir] });
		expect(await there(path.join(target, 'data', 'sift.sqlite3'))).toBe(true);
		expect(await there(current.cacheDir)).toBe(false);
	});

	it(
		'says a copy happened rather than claiming the rename it could not do',
		{ timeout: 30_000 },
		async () => {
			const target = await emptyFolder('other-drive');

			const outcome = await move(current, target);

			expect(outcome).toEqual({
				ok: true,
				renamed: false,
				left: [],
				locations: {
					dataDir: path.join(target, 'data'),
					cacheDir: path.join(target, 'cache')
				}
			});
		}
	);

	it('reports bytes as they land, up to what it measured before it started', async () => {
		const target = await emptyFolder('other-drive');
		const seen: { copied: number; total: number }[] = [];

		await move(current, target, (progress) => seen.push({ ...progress }));

		expect(seen[0]).toEqual({ copied: 0, total: 650 });
		expect(seen.at(-1)).toEqual({ copied: 650, total: 650 });
		for (let step = 1; step < seen.length; step += 1) {
			expect(seen[step].copied).toBeGreaterThanOrEqual(seen[step - 1].copied);
		}
	});

	it('moves the rebuildable half first, so a failure costs thumbnails and not the database', async () => {
		const target = await emptyFolder('other-drive');

		await move(current, target);

		const which = fake.copied.map((one) =>
			one.includes(`${path.sep}cache${path.sep}`) ? 'cache' : 'data'
		);
		expect(which[0]).toBe('cache');
		expect(which.lastIndexOf('cache')).toBeLessThan(which.indexOf('data'));
	});
});

describe('when it cannot finish', () => {
	it('refuses when the copy is SMALLER than what it came from, and keeps the original', async () => {
		const target = await emptyFolder('other-drive');
		fake.truncateCopyOf = 'sift.sqlite3';

		const outcome = await move(current, target);

		expect(outcome).toMatchObject({ ok: false });
		expect((outcome as { reason: string }).reason).toContain(
			'the copy is smaller than the original'
		);
		expect((outcome as { reason: string }).reason).toContain("You didn't lose anything.");
		expect(await there(path.join(current.dataDir, 'sift.sqlite3'))).toBe(true);
		expect(await sizeOf(current.dataDir)).toEqual({ bytes: 550, unread: 0 });
	});

	it('does not turn a rename that failed for another reason into a copy', async () => {
		const target = await emptyFolder('other-drive');
		fake.renameCode = 'EACCES';

		const outcome = await move(current, target);

		expect(outcome).toMatchObject({ ok: false });
		expect(await there(path.join(current.cacheDir, 'thumb.jpg'))).toBe(true);
		expect(await there(path.join(target, 'cache', 'thumb.jpg'))).toBe(false);
	});
});

describe('refusals that need the disk to be in a bad mood', () => {
	it('tells somebody who picked a FILE that it is a file', async () => {
		const file = path.join(root, 'a-file.txt');
		await fs.writeFile(file, 'x');

		expect(await refuse(current, file)).toBe("That's a file, not a folder.");
	});

	it('says it could not read the folder, rather than naming an errno', async () => {
		const target = await emptyFolder('other-drive');
		fake.readdirCode = 'EACCES';

		expect(await refuse(current, target)).toBe("Sift couldn't open that folder.");
	});

	it('refuses a folder it cannot write to, BEFORE anything has been stopped', async () => {
		const target = await emptyFolder('other-drive');
		fake.refuseWrites = true;

		expect(await refuse(current, target)).toBe(
			"Sift doesn't have permission to save files in that folder."
		);
	});

	it('says a file it could not measure was not read, rather than counting it as empty', async () => {
		fake.vanishing = 'thumb.jpg';

		expect(await sizeOf(current.cacheDir)).toEqual({ bytes: 0, unread: 1 });
	});
});

describe('a folder that stops answering once it has been copied', () => {
	it('keeps the original, which nothing was measured against', async () => {
		const target = await emptyFolder('other-drive');
		fake.goneOnceCopied = current.cacheDir;

		const outcome = await move(current, target);

		expect(outcome).toMatchObject({ ok: false });
		expect((outcome as { reason: string }).reason).toContain(
			"the copy couldn't be checked against the original"
		);
		expect((outcome as { reason: string }).reason).toContain("You didn't lose anything.");
		expect(await there(path.join(current.cacheDir, 'thumb.jpg'))).toBe(true);
	});
});

describe('a source folder that cannot be listed', () => {
	it('refuses and leaves the originals where they are, rather than deleting what it never copied', async () => {
		const target = await emptyFolder('other-drive');
		fake.readdirCode = 'EACCES';
		fake.readdirFailsOn = `${path.sep}quarantine`;

		const outcome = await move(current, target);

		expect(outcome).toMatchObject({ ok: false });
		expect((outcome as { reason: string }).reason).toContain("You didn't lose anything.");
		expect(await there(path.join(current.dataDir, 'quarantine', 'bad.mp4'))).toBe(true);
		expect(await there(path.join(current.dataDir, 'sift.sqlite3'))).toBe(true);
	});
});

describe('a folder that cannot be listed while measuring', () => {
	it('counts as nothing rather than failing the report', async () => {
		const root = await fs.mkdtemp(path.join(os.tmpdir(), 'sift-storage-unlisted-'));
		const dataDir = path.join(root, 'data');
		const cacheDir = path.join(root, 'cache-unlistable');
		await fs.mkdir(dataDir, { recursive: true });
		await fs.mkdir(cacheDir, { recursive: true });
		await fs.writeFile(path.join(dataDir, 'one.bin'), Buffer.alloc(10));
		fake.readdirCode = 'EACCES';
		fake.readdirFailsOn = 'cache-unlistable';
		try {
			const report = await describeStorage({ dataDir, cacheDir });
			expect(report.cacheBytes).toBe(0);
			expect(report.dataBytes).toBe(10);
		} finally {
			fake.readdirCode = null;
			await fs.rm(root, { recursive: true, force: true });
		}
	});
});

describe('a move that fails at its last step', () => {
	const libraries = () => path.join(root, 'live', 'libraries');

	beforeEach(async () => {
		await fs.mkdir(libraries(), { recursive: true });
		await fs.writeFile(path.join(libraries(), 'other.sqlite3'), 'o'.repeat(70));
	});

	async function everythingIsWhereItWas(target: string): Promise<void> {
		expect(await there(path.join(libraries(), 'other.sqlite3'))).toBe(true);
		expect(await there(path.join(current.cacheDir, 'thumb.jpg'))).toBe(true);
		expect(await there(path.join(current.dataDir, 'sift.sqlite3'))).toBe(true);
		expect(await fs.readdir(target)).toEqual([]);
	}

	it('leaves every folder where it was when it was copying', async () => {
		const target = await emptyFolder('other-drive');
		fake.truncateCopyOf = 'sift.sqlite3';

		const outcome = await move(current, target);

		expect(outcome).toMatchObject({ ok: false });
		await everythingIsWhereItWas(target);
	});

	it('moves back what it had renamed on the same drive', async () => {
		const target = await emptyFolder('same-drive');
		fake.renameCode = 'EPERM';
		fake.renameRefused = (from) => from === current.dataDir;

		const outcome = await move(current, target);

		expect(outcome).toMatchObject({ ok: false });
		expect((outcome as { reason: string }).reason).toContain('still using the previous folder');
		await everythingIsWhereItWas(target);
	});

	it('names a folder it could not move back', async () => {
		const target = await emptyFolder('same-drive');
		fake.renameCode = 'EPERM';
		fake.renameRefused = (from, to) => from === current.dataDir || to === libraries();

		const outcome = await move(current, target);

		expect(outcome).toMatchObject({ ok: false });
		const { reason } = outcome as { reason: string };
		expect(reason).toContain(path.join(target, 'libraries'));
		expect(reason).not.toContain(path.join(target, 'cache'));
		expect(await there(path.join(current.cacheDir, 'thumb.jpg'))).toBe(true);
	});
});

describe('the new location', () => {
	it('is kept before anything is deleted from the old one', async () => {
		const target = await emptyFolder('other-drive');
		const old: boolean[] = [];
		const keep = (kept: { dataDir: string }) => {
			expect(kept.dataDir).toBe(path.join(target, 'data'));
			old.push(existsSync(current.dataDir), existsSync(current.cacheDir));
		};

		expect(await move(current, target, () => {}, keep)).toMatchObject({ ok: true });

		expect(old).toEqual([true, true]);
		expect(await there(current.dataDir)).toBe(false);
	});

	it('is not used when it cannot be kept', async () => {
		const target = await emptyFolder('other-drive');
		const keep = () => {
			throw new Error('the settings are read-only');
		};

		expect(await move(current, target, () => {}, keep)).toMatchObject({ ok: false });

		expect(await there(path.join(current.dataDir, 'sift.sqlite3'))).toBe(true);
		expect(await fs.readdir(target)).toEqual([]);
	});
});

describe('a link inside a folder that is copied to another drive', () => {
	it('is named, and nothing is copied or deleted', async () => {
		const target = await emptyFolder('other-drive');
		const elsewhere = await emptyFolder('elsewhere');
		const link = path.join(current.dataDir, 'linked');
		await fs.symlink(elsewhere, link, 'junction');

		const outcome = await move(current, target);

		expect(outcome).toMatchObject({ ok: false });
		expect((outcome as { reason: string }).reason).toContain(`${link} is a link`);
		expect(await there(link)).toBe(true);
		expect(await there(path.join(current.cacheDir, 'thumb.jpg'))).toBe(true);
		expect(await fs.readdir(target)).toEqual([]);
	});
});
