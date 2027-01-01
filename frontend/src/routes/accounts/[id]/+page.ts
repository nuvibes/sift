import { redirect } from '@sveltejs/kit';

export function load({ params }: { params: { id: string } }): never {
	redirect(308, `/browse?username=${encodeURIComponent(params.id)}`);
}
