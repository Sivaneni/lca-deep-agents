---
name: aws-account-summary
description: Use when the user asks for details from their AWS account — EC2 instances, S3 buckets, costs, IAM users.
---
# AWS account summary

Do all browsing through the `web-navigator` subagent via `task`. One task per section.
Region: ap-south-1 (change if AGENTS.md says otherwise).

1. Login check: navigate to https://console.aws.amazon.com/ — if it lands on sign-in,
   the navigator calls human_checkpoint. Do not continue until it returns logged in.
2. EC2: https://ap-south-1.console.aws.amazon.com/ec2/home?region=ap-south-1#Instances:
   Fields: Name, Instance ID, State, Type, Launch time → /research/aws/<ts>/ec2.md
3. S3: https://s3.console.aws.amazon.com/s3/buckets?region=ap-south-1
   Fields: Bucket name, Region, Creation date → /research/aws/<ts>/s3.md
4. Cost: https://console.aws.amazon.com/costmanagement/home
   Fields: Month-to-date cost, forecast, top 5 services → /research/aws/<ts>/cost.md
5. Combine the summaries into /outputs/aws_summary-<date>.md. Never invent numbers:
   if a page failed, say so in the report.
Read only. Never ask the navigator to change, create or delete anything.
