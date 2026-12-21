/* A form card never lets the browser submit it: that reloads the page under whatever the pane
 * was about to say. */
import { flushSync, mount, unmount } from 'svelte';
import { createRawSnippet } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';

import FormCard from './FormCard.svelte';

let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

it("stops the browser's own submit and still tells the pane", () => {
	const onsubmit = vi.fn();
	drawn = mount(FormCard, {
		target: document.body,
		props: {
			onsubmit,
			children: createRawSnippet(() => ({ render: () => '<button type="submit">Save</button>' }))
		}
	});
	flushSync();
	const form = document.body.querySelector('form') as HTMLFormElement;
	const event = new SubmitEvent('submit', { bubbles: true, cancelable: true });

	form.dispatchEvent(event);

	expect(event.defaultPrevented).toBe(true);
	expect(onsubmit).toHaveBeenCalledTimes(1);
});
