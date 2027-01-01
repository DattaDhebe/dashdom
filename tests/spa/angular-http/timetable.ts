import { HttpClient } from "@angular/common/http";
import { firstValueFrom } from "rxjs";

interface Departure {
  platform: number;
  time: string;
}

export async function lookup(http: HttpClient, plain: boolean) {
  const path = "/departures/G24.json";
  let data: Departure;
  if (plain) {
    // The control reads the same JSON without Angular's header processing.
    data = await (await fetch(path)).json();
  } else {
    const response = await firstValueFrom(http.get<Departure>(path, { observe: "response" }));
    if (response.status !== 200 || !response.body ||
        response.headers.get("Content-Type") !== "application/json; charset=utf-8") {
      throw new Error("Unexpected timetable response");
    }
    data = response.body;
  }
  return "Platform " + data.platform + " at " + data.time;
}
