import { useRouter } from "next/router";

export default function Timetable() {
  const router = useRouter();
  return (
    <main>
      <h1>{`Departures for ${router.query.train}`}</h1>
      <p>Platform 9 at 10:25</p>
    </main>
  );
}
