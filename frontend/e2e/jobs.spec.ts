import { type Page } from '@playwright/test';
import { expect, test } from './test';
import { ADMIN, PASSWORD, signInAsAdmin } from './admin';

test('the dashboard is a screen, not a placeholder', async ({ page }) => {
	await signInAsAdmin(page);
	await page.goto('/settings/tasks?show=now');

	await expect(page.getByRole('heading', { name: 'Tasks and Activity' })).toBeVisible();
	await expect(page.getByText("This page doesn't have any settings yet.")).toHaveCount(0);
});

test('the queue is drawn from what the server answered with, not left blank', async ({ page }) => {
	await signInAsAdmin(page);
	const me = await page.request.get('/api/auth/me');
	const started = await page.request.post('/api/tasks/duplicates/run', {
		data: {},
		headers: { 'x-csrf-token': (await me.json()).csrf_token as string }
	});
	expect(started.ok(), await started.text()).toBeTruthy();
	const answer = (await started.json()) as { job_ids: string[]; on_activity: boolean };
	expect(answer.on_activity, 'the task chosen here is one Activity leaves off').toBe(true);

	const queue = (await (await page.request.get('/api/jobs?limit=50')).json()) as {
		jobs: { id: string; name: string }[];
	};
	const row = queue.jobs.find((job) => answer.job_ids.includes(job.id));
	expect(row, 'the task queued no job').toBeTruthy();

	await page.goto('/settings/tasks?show=now');

	const drawn = page.getByRole('table', { name: 'Task Queue' });
	await expect(drawn.getByText(row!.name).first()).toBeVisible();
});

test.describe('who is turned away', () => {
	test('somebody signed out gets nothing from the API itself', async ({ request }) => {
		const listed = await request.get('/api/jobs');

		expect(listed.status()).toBe(401);
	});
});
