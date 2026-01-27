require('dotenv').config();
const fetch = require('node-fetch');

async function testRunway() {
  try {
    console.log('Testing Runway API...');
    console.log('API Key:', process.env.RUNWAY_API_KEY ? 'Found (length: ' + process.env.RUNWAY_API_KEY.length + ')' : 'NOT FOUND');
    console.log('');
    
    // Test image - a simple 1x1 pixel PNG as base64
    const testImage = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
    
    console.log('Sending request to Runway API...');
    const response = await fetch('https://api.dev.runwayml.com/v1/image_to_video', {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${process.env.RUNWAY_API_KEY}`,
        'Content-Type': 'application/json',
        'X-Runway-Version': '2024-11-06',
      },
      body: JSON.stringify({
        model: 'gen4_turbo',
        promptImage: testImage,
        promptText: 'A timelapse on a sunny day with clouds flying by',
        ratio: '1280:720',
        duration: 5,
      })
    });
    
    console.log('Status:', response.status);
    console.log('Status Text:', response.statusText);
    console.log('');
    
    const result = await response.json();
    console.log('Response:', JSON.stringify(result, null, 2));
    
    if (result.id) {
      console.log('');
      console.log('✅ SUCCESS! Task ID:', result.id);
      console.log('The API is working correctly!');
    } else if (result.error) {
      console.log('');
      console.log('❌ Error:', result.error);
    }
    
  } catch (error) {
    console.error('Error:', error.message);
  }
}

testRunway();
