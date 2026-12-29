import { useEffect, useState } from "react";
import { useRouter } from "next/router";

export default function Departures() {
  const router = useRouter();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  if (!mounted) return <p>Loading departures</p>;
  return (
    <main>
      <h1>{router.query.train === "G24" ? "Train G24" : "Choose a train"}</h1>
      <button onClick={() => router.push("/?train=G24", undefined, { shallow: true })}>
        Take G24
      </button>
      {router.query.train === "G24" && (
        <button onClick={() => router.push("/timetable?train=G24")}>View timetable</button>
      )}
    </main>
  );
}
