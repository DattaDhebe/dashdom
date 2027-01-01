# DashDOM v2.1.1 on Windows 11

[Replay all six browsers](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.1) · [Inspect the raw timings](https://github.com/DattaDhebe/dashdom/blob/6ef43cc2bbcc6009dd8981cf274626289a6532ae/docs/results/release-windows/v2.1.1/timing/report.json)

Each round had 20 local tasks. The process was already running. DashDOM used MCP. The five other browsers used Playwright. These animations show selected results from the same 80 rounds. The bars animate to the recorded values, and their motion does not represent elapsed time. All six browsers produced 1,600 correct results each. The local server logged four connection resets during the test. All 80 rounds are included. Machine load varied. This test excludes startup, live websites, rendering and model inference.

![Median time for 20 local tasks for DashDOM 68.9 ms, Chrome for Testing 577.1 ms, Microsoft Edge 749.5 ms](dashdom-median.gif)

![P95 TIME FOR 20 LOCAL TASKS for DASHDOM 82.4 ms, CHROME FOR TESTING 668.6 ms, MICROSOFT EDGE 849.2 ms](dashdom-p95.gif)

![Median time for 20 local tasks for DASHDOM 68.9 ms, WEBKIT 457 ms, FIREFOX 844.8 ms](dashdom-webkit.gif)

![Median time for 20 local tasks for DASHDOM 68.9 ms, CHROME FOR TESTING 577.1 ms, BRAVE 702.4 ms](dashdom-brave.gif)

![DASHDOM ACROSS TWO SCHEDULES for SCHEDULE 375923 69.8 ms, SCHEDULE 887419 67.6 ms, COMBINED 68.9 ms](dashdom-spread.gif)

![P95 TIME FOR 20 LOCAL TASKS for DASHDOM 82.4 ms, WEBKIT 553.7 ms, FIREFOX 1017.4 ms](dashdom-tail.gif)

![CORRECT ANSWERS BY BROWSER for DASHDOM 1600, CHROME FOR TESTING 1600, MICROSOFT EDGE 1600](dashdom-answers.gif)

