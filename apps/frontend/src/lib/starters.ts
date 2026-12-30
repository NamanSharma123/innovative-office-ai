// Editable native draft content. Sheet rows are tab-delimited and deck pages use form feed.
export interface Starter { name:string; kind:'sheets'|'slides'; text:string }
const sheet = (name:string, headers:string, rows:string[]):Starter =>
  ({name, kind:'sheets', text:[headers,...rows].map(row=>row.replaceAll('|','\t')).join('\n')});
const deck = (name:string, pages:string[]):Starter =>
  ({name, kind:'slides', text:pages.map(page=>page.replace('|','\n')).join('\f')});

export const STARTERS: Starter[] = [
  sheet('Monthly budget','Category|Planned|Actual', ['Rent|0|0','Food|0|0','Travel|0|0','Other|0|0','Total|=SUM(B2:B5)|=SUM(C2:C5)']),
  sheet('Attendance register','Employee|Mon|Tue|Wed|Thu|Fri', ['Name 1','Name 2','Name 3']),
  sheet('Salary sheet','Employee|Basic|Allowance|Deduction|Net paid', ['Name 1|0|0|0|0','Name 2|0|0|0|0','Totals|=SUM(B2:B3)|=SUM(C2:C3)|=SUM(D2:D3)|=SUM(E2:E3)']),
  sheet('Expense tracker','Date|Description|Category|Amount', ['|Travel|Transport|0','|Supplies|Office|0','|Meals|Food|0','Total|||=SUM(D2:D4)']),
  sheet('Stock management','SKU|Item|Opening|Received|Issued|Closing', ['001|Item 1|0|0|0|0','002|Item 2|0|0|0|0']),
  ...['Sales register','Purchase register','Invoice register'].map(name=>sheet(name,'Date|Reference|Party|Amount|Status',
    ['|001||0|Pending','|002||0|Pending','|003||0|Pending','Total|||=SUM(D2:D4)'])),
  sheet('Student marksheet','Student|Maths|Science|English', ['Name 1|0|0|0','Name 2|0|0|0','Average|=AVERAGE(B2:B3)|=AVERAGE(C2:C3)|=AVERAGE(D2:D3)']),
  sheet('Profit and loss statement','Account|Income|Expense', ['Sales|0|0','Other income|0|0','Operations|0|0','Total|=SUM(B2:B4)|=SUM(C2:C4)']),
  deck('Business presentation',['Business proposal|Company and date','Opportunity|Customer needs and market size','Solution|Product and pricing','Decision|Next steps and owner']),
  deck('Educational presentation',['Lesson title|Subject and class','Objectives|What will we learn?','Activity|Instructions and materials','Review|Questions and answers']),
  deck('Project report',['Project update|Team and reporting period','Progress|Completed milestones','Risks|Impact and mitigation','Next steps|Owner and target date']),
  deck('Company introduction',['Company name|What we do','Our team|People and roles','Services|Who we serve','Contact|How to reach us']),
  deck('Sales presentation',['Customer proposal|Prepared for','Customer priorities|Goals and constraints','Offer|Scope and pricing','Action plan|Milestones and dates']),
  deck('Training presentation',['Training session|Topic and facilitator','Learning goals|Skills to practise','Demonstration|Step by step','Practice|Exercise and feedback','Wrap-up|Resources and contacts']),
];
