import { redirect } from '@sveltejs/kit';

import { resolveAddress, settingsPath } from '$lib/settings-ui/sections';

export function load(): void {
	redirect(308, settingsPath(resolveAddress('tasks', 'activity.decisions')));
}
