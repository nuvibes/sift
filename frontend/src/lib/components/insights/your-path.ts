import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { toasts } from '$lib/shell/toasts.svelte';

export type PathAnswer = components['schemas']['Path'];
export type LearningPath = components['schemas']['LearningPath'];
export type PathGoal = components['schemas']['Goal'];

export function pathProgress(path: Pick<LearningPath, 'goals'>): string {
	const done = path.goals.filter((goal) => goal.done).length;
	return `${done.toLocaleString()} of ${path.goals.length.toLocaleString()} done`;
}

export function readPath(): Promise<PathAnswer> {
	return api.get<PathAnswer>('/insights/path');
}

let known: Set<string> | null = null;

export function celebrate(answer: Pick<PathAnswer, 'paths'>): string[] {
	const goals = answer.paths.flatMap((path) => path.goals);
	const reached = new Set(goals.filter((goal) => goal.done).map((goal) => goal.id));
	const said: string[] = [];
	if (known !== null) {
		for (const goal of goals) {
			if (goal.done && !known.has(goal.id)) said.push(`Goal reached: ${goal.title}`);
		}
	}
	known = reached;
	for (const line of said) toasts.show(line, { tone: 'success', icon: 'check_circle' });
	return said;
}

export function forgetPathSession(): void {
	known = null;
}
