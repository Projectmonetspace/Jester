# A small ordinary Windows program for test_native.py: made-up contacts, nothing real.
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$f = New-Object Windows.Forms.Form -Property @{ Text = 'Friends - TestBook'; Width = 420; Height = 420; StartPosition = 'Manual'; Location = '40,40' }
$name = New-Object Windows.Forms.TextBox -Property @{ Left = 20; Top = 20; Width = 220; AccessibleName = 'Name' }
$note = New-Object Windows.Forms.TextBox -Property @{ Left = 20; Top = 50; Width = 340; Height = 60; Multiline = $true; AccessibleName = 'Note'; Text = 'First line' }
$add = New-Object Windows.Forms.Button -Property @{ Left = 250; Top = 18; Text = 'Add' }
$vip = New-Object Windows.Forms.CheckBox -Property @{ Left = 20; Top = 120; Text = 'Favourite' }
$ask = New-Object Windows.Forms.Button -Property @{ Left = 250; Top = 120; Text = 'About' }
$list = New-Object Windows.Forms.ListBox -Property @{ Left = 20; Top = 160; Width = 340; Height = 95; AccessibleName = 'People' }
1..40 | ForEach-Object { [void]$list.Items.Add("Person $_") }
$add.Add_Click({ [void]$list.Items.Insert(0, $name.Text); $name.Text = ''; $list.TopIndex = 0 })
$ask.Add_Click({ [void][Windows.Forms.MessageBox]::Show($f, 'TestBook 1.0', 'About TestBook') })
$send = New-Object Windows.Forms.Button -Property @{ Left = 20; Top = 270; Text = 'Send' }
$sent = New-Object Windows.Forms.Label -Property @{ Left = 120; Top = 275; Width = 200; Text = 'Nothing sent' }
$script:n = 0
$send.Add_Click({ $script:n++; $sent.Text = "Sent $($script:n) to $($name.Text)" })
$f.AcceptButton = $add
$f.Controls.AddRange(@($name, $add, $note, $vip, $ask, $list, $send, $sent))
[Windows.Forms.Application]::Run($f)
