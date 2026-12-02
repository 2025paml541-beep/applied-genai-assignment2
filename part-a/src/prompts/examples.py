"""Worked examples for the three-shot and CREATE prompts.

Taken from corpus documents that are NOT in the golden set (azure_007 p.21, aws_145 p.38), so no evaluation question
or answer appears in a prompt. One table answer, one diagram answer and one refusal, so the model sees the citation
style for both non-text modalities and sees that refusing is a correct answer when the sources are off-topic.
"""
EXAMPLES = [
    dict(scope="GCP, AZURE",
         question="Which Azure service corresponds to Google Cloud Persistent Disk?",
         source="[S1] azure_007 p.21 (table) Google Cloud to Azure Services Comparison > Block storage\n"
                "|service|||||\n|---|---|---|---|---|\n|Persistent Disk Local SSD|Azure Disk Storage|Azure Disk Storage|"
                "Azure Disk Storage|Solid-state drive (SSD) storage optimized for input/output (I/O)- intensive read "
                "and write operations.|",
         answer="Azure Disk Storage corresponds to Google Cloud Persistent Disk [S1]."),
    dict(scope="AWS",
         question="In the software VPN option for Amazon VPC, where does the VPN appliance run?",
         source="[S1] aws_145 p.38 (figure) Amazon Virtual Private Cloud Network Connectivity Options > Software VPN\n"
                "Labels: AWS Cloud | Region | VPC | Availability Zone A | Public subnet | EC2 software VPN appliance | "
                "Internet | Private subnet | Internet gateway | Amazon EC2",
         answer="The VPN appliance is software running on an Amazon EC2 instance in a public subnet of the VPC [S1]."),
    dict(scope="AWS",
         question="What is the monthly price of an AWS Transit Gateway attachment?",
         source="[S1] aws_145 p.38 (figure) Amazon Virtual Private Cloud Network Connectivity Options > Software VPN\n"
                "Labels: AWS Cloud | Region | VPC | Public subnet | EC2 software VPN appliance | Internet gateway",
         answer="{REFUSAL}"),
]
