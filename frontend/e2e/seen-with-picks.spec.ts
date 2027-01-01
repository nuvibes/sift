import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { signInAsAdmin } from './admin';
import {
	namePeopleOn,
	removePeople,
	removePhotos,
	seedPeople,
	seedPhotos,
	type SeededFolder
} from './seed';

test.describe.configure({ mode: 'serial' });

const STAMP = Date.now();
let folder: SeededFolder;
let people: string[] = [];
const STEM = `e2e-seen-${STAMP}`;
const COMPANION = `${STEM}-001`;

test.beforeAll(async ({ browser }) => {
	const page = await browser.newPage();
	await signInAsAdmin(page);
	folder = await seedPhotos(page, `seen-${STAMP}`, 3);
	people = await seedPeople(page, STEM, 3);
	const [a, b, c] = folder.assetIds;
	await namePeopleOn(page, [a, b, c], [people[0]]);
	await namePeopleOn(page, [a, b], [people[1]]);
	await namePeopleOn(page, [c], [people[2]]);
	await page.close();
});

test.afterAll(async ({ browser }) => {
	const page = await browser.newPage();
	await signInAsAdmin(page);
	await removePeople(page, people);
	if (folder) await removePhotos(page, folder);
	await page.close();
});

const filesTab = (page: Page) =>
	page
		.getByRole('navigation', { name: /^What to show for / })
		.getByRole('link', { name: /^Files/ });

test('a picture pressed on Seen with washes, filters the address and the Files count, and clears', async ({
	page
}) => {
	await signInAsAdmin(page);
	await page.goto(`/people/${people[0]}?show=people`);

	const picture = page.getByRole('button', { name: `Filter the files to ${COMPANION}` });
	await expect(picture).toBeVisible();
	await expect(filesTab(page)).toContainText('3');

	await picture.click();

	await expect(picture).toHaveAttribute('aria-pressed', 'true');
	const pressed = page.locator('.card:has([aria-pressed="true"])');
	await expect(pressed).toHaveCount(1);
	await expect(pressed).toContainText(COMPANION);
	await expect.poll(() => new URL(page.url()).searchParams.getAll('people')).toContain(COMPANION);
	await expect(filesTab(page)).toContainText('2');
	await expect(page.getByRole('button', { name: /Clear picks/ })).toBeVisible();

	await filesTab(page).click();
	await expect(page).toHaveURL(new RegExp(`/people/${people[0]}\\?`));
	expect(new URL(page.url()).searchParams.getAll('people')).toContain(COMPANION);
	await expect(page.locator('.tile')).toHaveCount(2);
	await expect(page.getByText(COMPANION, { exact: true }).first()).toBeVisible();

	await page.getByRole('button', { name: /Clear picks/ }).click();
	await expect.poll(() => new URL(page.url()).searchParams.getAll('people')).toEqual([]);
	await expect(filesTab(page)).toContainText('3');
	await expect(page.locator('.tile')).toHaveCount(3);
	await expect(page.getByRole('button', { name: /Clear picks/ })).toHaveCount(0);
});
