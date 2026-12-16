import pandas as pd

# Create sample product price data
data = {
    'Item Code': ['EQ-001', 'EQ-002', 'EQ-003', 'EQ-004', 'EQ-005', 'EQ-006', 'EQ-007', 'EQ-008'],
    'Product Name': [
        'Hydraulic Press 5T',
        'Laser Cutter Pro',
        'Welding Robot Arm',
        'CNC Milling Machine',
        'Industrial Conveyor Belt',
        'Quality Inspection Camera',
        'PLC Controller Panel',
        'Metal Cutting Saw Blade Set'
    ],
    'Catalog Price (INR)': [45000, 125000, 89000, 275000, 67000, 52000, 98000, 34000],
    'Validity Days': [30, 60, 45, 90, 30, 45, 60, 30],
    'Notes': [
        'Standard industrial press',
        'High-end cutting equipment',
        'Automated welding solution',
        'Precision manufacturing tool',
        'Belt length: 10 meters',
        'Visual inspection system',
        'Programmable logic controller',
        '10 blades included'
    ]
}

df = pd.DataFrame(data)
df.to_excel('data/sample/sample_prices.xlsx', index=False)
print(f"Created sample_prices.xlsx with {len(df)} product items")
