export function endsAfter(rest: number, end: () => Promise<void> | void): () => void {
	let letGo = false;
	let timer: ReturnType<typeof setTimeout>;
	const wait = () => {
		timer = setTimeout(async () => {
			await end();
			if (!letGo) wait();
		}, rest);
	};
	wait();
	return () => {
		letGo = true;
		clearTimeout(timer);
	};
}
